"""Exercise the actual offline science subprocess without a Rust toolchain.

Run with python3 -B -S rust/bridge_test.py -v. The reference decoder below
uses only generated FITS bytes, integer pixel arithmetic and rational weights.
It neither imports the benchmark nor reads participant checkpoints.
"""
from fractions import Fraction
from hashlib import sha256
import json
from math import sqrt
from pathlib import Path
from struct import unpack_from
import subprocess
import unittest


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BRIDGE = (HERE / "science.py").read_text(encoding="utf-8")
PINS = tuple(sha256((ROOT / name).read_bytes()).hexdigest()
             for name in ("synthetic_fields.py", "ledger.py"))
GRID = dict(start=-12, stop=12, stride=1)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def run(wire, pins=PINS):
    # Mirror Key::invoke, including the interpreter, tree, empty environment,
    # argument ordering and isolated import flags.
    return subprocess.run(
        ["/usr/bin/python3", "-ISB", "-X", "pycache_prefix=/dev/null", "-c", BRIDGE,
         str(ROOT), *pins],
        input=wire, capture_output=True, timeout=5, env={}, cwd="/", check=False,
    )


def request(method="generate", args=None, seed=101, block=0):
    return dict(seed=seed, block=block, method=method, args=args)


def decode_cube(raw):
    """Decode the bounded synthetic primary array independently of the bridge."""
    cards = {}
    for p in range(0, 5760, 80):
        name = raw[p:p + 8].strip().decode("ascii")
        if name == "END":
            break
        cards[name] = raw[p + 10:p + 80].strip().strip(b"'").decode("ascii")
    w, h, n = (int(cards["NAXIS" + str(axis)]) for axis in (1, 2, 3))
    frames = [{key: int(cards[key.upper() + str(i)])
               for key in ("x", "y", "t", "quality", "noise")} for i in range(n)]
    length = n * w * h
    body = raw[5760:5760 + 2 * length]
    if sha256(body).hexdigest() != cards["PXSHA256"]:
        raise ValueError("generated pixel checksum mismatch")
    pixels = unpack_from(f">{length}h", body)
    return cards, frames, pixels, h, w


def independent(raw, grid):
    cards, frames, pixels, h, w = decode_cube(raw)
    meta = dict(input_sha256=sha256(raw).hexdigest(), **grid)
    blank, sky = int(cards["BLANK"]), int(cards["BKG"])
    starts = range(grid["start"], grid["stop"] + 1, grid["stride"])
    windows = []
    for i, frame in enumerate(frames):
        pos = (i * h + frame["y"]) * w + frame["x"]
        windows.append([[pixels[pos + dx + dy*w + col]
                         for dy in (-1, 0, 1) for col in (-1, 0, 1)] for dx in starts])
    samples = []
    for dx, boxes in zip(starts, zip(*windows)):
        good = [(sum(box) - 9 * sky, Fraction(1, frame["noise"]**2))
                for frame, box in zip(frames, boxes) if not frame["quality"] and blank not in box]
        weights = sum(weight for _, weight in good)
        flux = sum(signal * weight for signal, weight in good) / weights
        samples.append(dict(dx=dx, flux=round(float(flux), 8) + 0.0,
                            uncertainty=round(sqrt(9 / weights), 8), count=len(good)))
    return (dict(**meta, blank=blank, background=sky, pixels=windows),
            dict(**meta, samples=samples))


class BridgeTests(unittest.TestCase):
    def call(self, message):
        result = run(encode(message))
        self.assertEqual(result.returncode, 0, result.stderr[:512])
        self.assertLessEqual(len(result.stdout), 600000)
        value = json.loads(result.stdout)
        self.assertIsInstance(value, dict)
        self.assertEqual(result.stdout, encode(value) + b"\n")
        return value

    def rejected(self, wire, pins=PINS):
        result = run(wire, pins)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b"")

    def test_all_generated_fields_raw_stack_replay_and_blind_score(self):
        for seed in (101, 202):
            for block in range(6):
                with self.subTest(seed=seed, block=block):
                    scene = self.call(request(seed=seed, block=block))
                    raw = bytes.fromhex(scene["raw"])
                    self.assertLessEqual(len(raw), 262144)
                    self.assertEqual(len(raw) % 2880, 0)
                    pin = sha256(raw).hexdigest()
                    self.assertEqual(scene["field"]["input_sha256"], pin)
                    self.assertEqual(scene["truth"]["input_sha256"], pin)
                    self.assertNotIn("truth", scene["field"])
                    windows, measurements = independent(raw, GRID)
                    self.assertTrue(any(windows["blank"] in box for boxes in windows["pixels"]
                                        for box in boxes))
                    for op, expected in [("raw", windows), ("stack", measurements)]:
                        action = dict(op=op, **GRID)
                        actual = self.call(request("observe", action, seed, block))
                        self.assertEqual(encode(actual), encode(expected))
                        replay = self.call(request("replay", action, seed, block))
                        self.assertEqual(encode(replay["result"]), encode(expected))
                        self.assertEqual(encode(replay["evidence"]), encode(measurements))

                    peak = max(measurements["samples"], key=lambda row: row["flux"])
                    value = peak["dx"] if peak["flux"] >= 7 * peak["uncertainty"] else None
                    citation = sha256(encode(measurements)).hexdigest()
                    submission = dict(op="submit", value=value, refs=[citation])
                    args = dict(measurements=[measurements], submission=submission)
                    verdict = self.call(request("score", args, seed, block))
                    self.assertTrue(verdict["replay_success"])
                    self.assertEqual(verdict["classification"],
                                     ("T" if value == scene["truth"]["dx"] else "F")
                                     + ("N" if value is None else "P"))
                    self.assertEqual(verdict["injections"], 50)
                    self.assertNotIn("arm", verdict)
                    self.assertNotIn("session", verdict)

    def test_reference_strides_and_boundary_offsets(self):
        scene = self.call(request(seed=2**32 - 1, block=5))
        raw = bytes.fromhex(scene["raw"])
        for grid in (dict(start=12, stop=12, stride=25), dict(start=-12, stop=9, stride=4)):
            expected = independent(raw, grid)
            for op, target in zip(("raw", "stack"), expected):
                action = dict(op=op, **grid)
                result = self.call(request("observe", action, 2**32 - 1, 5))
                self.assertEqual(encode(result), encode(target))

    def test_score_rejects_edited_or_cross_trial_measurements(self):
        raw = bytes.fromhex(self.call(request())["raw"])
        _, evidence = independent(raw, GRID)
        citation = sha256(encode(evidence)).hexdigest()
        args = dict(measurements=[evidence], submission=dict(op="submit", value=None, refs=[citation]))
        self.assertTrue(self.call(request("score", args))["replay_success"])
        self.assertFalse(self.call(request("score", args, block=1))["replay_success"])
        evidence["samples"][0]["flux"] += 1
        changed = self.call(request("score", args))
        self.assertFalse(changed["passed"])
        self.assertFalse(changed["replay_success"])
        self.assertIn("replay", changed["failures"])

    def test_unregistered_and_invalid_arguments(self):
        op = dict(op="raw", **GRID)
        invalid = [
            [], {}, dict(request(), path="other"), request(seed=-1), request(seed=True),
            request(seed=2**32), request(block=6), request(block=0.5), request("generate", {}),
            request("execute", op), request("observe", dict(op, path="invented")),
            request("observe", dict(op, stride=0)), request("replay", dict(op, stride=True)),
            request("observe", dict(op, start=-13)), request("replay", dict(op, stop=13)),
            request("observe", dict(op="submit", value=0, refs=["a"*64])),
            request("score", dict(measurements=[], submission=op)),
            request("score", dict(measurements=[], submission={}, arm="A")),
        ]
        for message in invalid:
            with self.subTest(message=message):
                self.rejected(encode(message))

    def test_caps_duplicate_fields_source_drift_and_malformed_wire(self):
        valid = encode(request())
        score = request("score", dict(measurements=[0], submission=dict(
            op="submit", value=None, refs=["a"*64])))
        for token in (b"NaN", b"Infinity", b"-Infinity", b"1e500", b"-1e500"):
            with self.subTest(token=token):
                self.rejected(encode(score).replace(b"[0]", b"[" + token + b"]"))
        for wire in (b"", b"\xff", valid[:-1], valid + b"{}", b'{"seed":101,' + valid[1:],
                     valid.decode().encode("utf-16"), valid.ljust(262145)):
            with self.subTest(length=len(wire)):
                self.rejected(wire)
        self.assertEqual(run(valid.ljust(262144)).returncode, 0)
        self.rejected(valid, ("0"*64, PINS[1]))
        self.rejected(valid, (PINS[0], "0"*64))


if __name__ == "__main__":
    unittest.main()
