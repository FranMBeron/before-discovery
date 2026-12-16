"""Invented fields only. Every fixture is built in memory for this test."""
from copy import deepcopy
from hashlib import sha256
from importlib.util import find_spec
from io import BytesIO
import json
import unittest
from unittest.mock import patch

import synthetic_fields as fields


FULL = dict(op="raw", start=-12, stop=12, stride=1)


def submit(value, *rows):
    return dict(op="submit", value=value, refs=[fields.digest(row) for row in rows])


def estimate(row):
    """A test double with only public measurements."""
    best = max(row["samples"], key=lambda r: r["flux"] / r["uncertainty"])
    return best["dx"] if best["flux"] > 10*best["uncertainty"] else None


class FieldTests(unittest.TestCase):
    def test_permissions_and_closed_bounded_grammar(self):
        ordinary, domain = fields.schema(False), fields.schema(True)
        self.assertEqual(set(ordinary), {"raw", "submit"})
        self.assertEqual(set(domain) - set(ordinary), {"stack"})
        self.assertEqual(ordinary, {k: domain[k] for k in ordinary})
        fields.validate(FULL, tools=False)
        stack = dict(FULL, op="stack")
        fields.validate(stack, tools=True)
        with self.assertRaises(ValueError):
            fields.validate(stack, tools=False)
        for seed, index in ((True, 1), (0, 6), (0, -1), (-1, 0), (0, True), (2**32, 5)):
            with self.assertRaises(ValueError):
                fields.generate(seed, index)
        for change in (dict(start=True), dict(stop=1.0), dict(stop=13), dict(start=-13),
                       dict(start=1, stop=-1), dict(stride=False), dict(stride=0),
                       dict(stride=26), dict(code="..."), dict(op="unknown")):
            for operation in (fields.observe, fields.replay):
                with self.assertRaisesRegex(ValueError, "bounds|operation"):
                    operation(b"", dict(FULL, **change))
        action = dict(op="submit", value=None, refs=["0"*64])
        fields.validate(action)
        for change in (dict(value=True), dict(value=-13), dict(value=13.0), dict(refs=[]),
                       dict(refs=["a"*64]*2), dict(refs=["invalid"]), dict(refs=[None]),
                       dict(refs=[f"{i:064x}" for i in range(65)]), dict(arm="A")):
            with self.assertRaises(ValueError):
                fields.validate(dict(action, **change))

    def test_repeatable_shapes_tracks_cadences_noise_missing_and_hidden_metadata(self):
        shapes, cadences, tracks, noises, sizes = set(), set(), set(), set(), set()
        for block in range(6):
            raw, key = fields.generate(39857, block)
            self.assertEqual((raw, key), fields.generate(39857, block))
            self.assertTrue(raw.startswith(b"SIMPLE  ="))
            self.assertEqual(len(raw) % 2880, 0)
            self.assertLess(len(raw), 256*1024)
            info = fields.public(raw)
            self.assertEqual(set(info), {"input_sha256", "shape", "unit", "bounds", "frames"})
            self.assertEqual(info["input_sha256"], key["input_sha256"])
            self.assertLess(len(json.dumps(info)), 1024)
            for hidden in (b"injected", b"seed", b"label", b"target", b"shift", b"block"):
                self.assertNotIn(hidden, raw[:5760].lower())
            frames = info["frames"]
            self.assertEqual(sum(frame["quality"] for frame in frames), 1)
            for frame in frames:
                self.assertEqual(set(frame), {"t", "x", "y", "noise", "quality"})
            shapes.add(tuple(info["shape"]))
            sizes.add(len(frames))
            cadences.update(b["t"]-a["t"] for a, b in zip(frames, frames[1:]))
            tracks.add(tuple((f["x"], f["y"]) for f in frames))
            noises.update(f["noise"] for f in frames)
            samples = fields.observe(raw, FULL)["samples"]
            self.assertEqual({row["count"] for row in samples}, {len(frames)-2, len(frames)-1})
            self.assertTrue(all(s["uncertainty"] > 0 for s in samples))
        for variety in (shapes, cadences, tracks, noises, sizes):
            self.assertGreater(len(variety), 1)

    @unittest.skipUnless(find_spec("astropy"), "optional FITS interoperability")
    def test_astropy_reads_masks_clutter_and_injections(self):
        from acquisition import offline_coordinates
        with offline_coordinates():
            from astropy.io import fits
            import numpy as np
            for block in range(6):
                raw, key = fields.generate(2239, block)
                info = fields.public(raw)
                with fits.open(BytesIO(raw), memmap=False) as hdus:
                    hdus.verify("exception")
                    self.assertEqual(len(hdus), 1)
                    cube = hdus[0].data
                    self.assertEqual(cube.shape, (len(info["frames"]), *info["shape"]))
                    self.assertEqual(np.isnan(cube).sum(), 1)
                    for frame, meta in zip(cube, info["frames"]):
                        y = meta["y"]
                        for other in (y-9, y+9):
                            self.assertGreater(frame[other].max(), hdus[0].header["BKG"] + 40)
                        self.assertEqual(bool(np.nanmax(frame[y]) > hdus[0].header["BKG"] + 25),
                                         key["dx"] is not None)

    def test_raw_windows_have_pixels_only_and_reproduce_blind_citations(self):
        from autonomy_fixture import _reduce
        for block in range(6):
            raw, _ = fields.generate(243819, block)
            info = fields.public(raw)
            for stride in (1, 2, 5, 25):
                request = dict(FULL, stride=stride)
                with patch.object(fields, "_rectangle", side_effect=AssertionError), \
                        patch.object(fields, "_stack", side_effect=AssertionError):
                    crop = fields.windows(raw, request)
                self.assertEqual(set(crop), {"input_sha256", "start", "stop", "stride",
                                             "pixels", "background", "blank"})
                self.assertEqual(len(crop["pixels"]), len(info["frames"]))
                self.assertTrue(all(len(box) == 9 for frame in crop["pixels"] for box in frame))
                self.assertLess(len(json.dumps(crop)), 16384)
                with patch.object(fields, "windows", side_effect=AssertionError):
                    self.assertEqual(crop, fields.replay_windows(raw, request))
                    expected = fields.replay(raw, request)
                self.assertEqual(fields.digest(_reduce(info, crop)), fields.digest(expected))
                if stride == 1:
                    self.assertTrue(any(crop["blank"] in box for f in crop["pixels"] for box in f))
            for read in (fields.windows, fields.replay_windows):
                with self.assertRaises(ValueError):
                    read(raw, dict(FULL, op="stack"))
                with self.assertRaises(ValueError):
                    read(raw, dict(FULL, stride=False))

    def test_changed_header_pixels_padding_and_cross_field_keys_fail(self):
        raw, key = fields.generate(4507, 0)
        for invalid in (None, b"", raw[:2880], raw[:-1], raw + bytes(2880),
                        b"X"+raw[1:], raw[:6100]+bytes([raw[6100] ^ 1])+raw[6101:],
                        raw[:-1]+b"x", raw.replace(b"BITPIX", b"bitpix")):
            with self.assertRaises(ValueError):
                fields.public(invalid)
        row = fields.observe(raw, FULL)
        action = submit(estimate(row), row)
        for invalid in (None, {}, fields.generate(4507, 1)[1],
                        dict(key, arm="C"), dict(key, dx=True), dict(key, injected_flux=0)):
            with self.assertRaises(ValueError):
                fields.score(raw, invalid, [row], action)

    def test_held_out_answers_and_controls_without_access_to_key(self):
        for seed in (0, 18937, 2**32-1):
            answers = []
            for block in range(6):
                with self.subTest(seed=seed, block=block):
                    raw, key = fields.generate(seed, block)
                    with patch.object(fields, "_stack", side_effect=AssertionError):
                        row = fields.observe(raw, FULL)
                    with patch.object(fields, "_rectangle", side_effect=AssertionError):
                        self.assertEqual(row, fields.observe(raw, dict(FULL, op="stack")))
                    self.assertNotIn("op", row)
                    self.assertLess(len(json.dumps(row)), 3072)
                    choice = estimate(row)
                    answers.append(choice)
                    with patch.object(fields, "generate", side_effect=AssertionError), \
                            patch.object(fields, "_rectangle", side_effect=AssertionError), \
                            patch.object(fields, "_stack", side_effect=AssertionError), \
                            patch.object(fields, "observe", side_effect=AssertionError):
                        self.assertEqual(fields.digest(fields.replay(raw, FULL)), fields.digest(row))
                        report = fields.score(raw, key, [row], submit(choice, row))
                    self.assertTrue(report["passed"], report)
                    self.assertIs(report["replay_success"], True)
                    self.assertEqual(report["classification"], "TP" if choice is not None else "TN")
                    self.assertEqual(report["validated_detections"], int(choice is not None))
                    self.assertEqual(report["false_positives"], 0)
                    self.assertEqual(report["injections"], 50)
                    self.assertAlmostEqual(report["median_recovery"], 1)
            self.assertEqual(answers.count(None), 2)
            self.assertEqual(len(set(answers)), 5)
            self.assertTrue(set(answers) - {-4, 0, 4, None})
            if seed == 0:
                self.assertIn(0, answers)  # Zero shift is a real detection.

    def test_signed_zero_canonicalization_across_all_routes(self):
        for seed, block in ((9001, 2), (815, 4), (836, 3)):
            raw, key = fields.generate(seed, block)
            reference = fields.replay(raw, FULL)
            for op in ("raw", "stack"):
                row = fields.observe(raw, dict(FULL, op=op))
                self.assertEqual(fields.digest(reference), fields.digest(row))
                self.assertTrue(fields.score(raw, key, [row], submit(estimate(row), row))["passed"])

    def test_masked_peak_need_not_maximize_signal_to_noise(self):
        raw, key = fields.generate(2445, 0)
        row = fields.observe(raw, FULL)
        flux_peak = max(row["samples"], key=lambda sample: sample["flux"])["dx"]
        snr_peak = estimate(row)
        self.assertNotEqual(flux_peak, snr_peak)
        self.assertTrue(fields.score(raw, key, [row], submit(flux_peak, row))["passed"])
        self.assertIn("displacement", fields.score(raw, key, [row], submit(snr_peak, row))["failures"])

    def test_empty_coverage_and_positive_citations(self):
        raw, key = fields.generate(101, 0)
        left = fields.observe(raw, dict(FULL, stop=0, stride=3))
        right = fields.observe(raw, dict(FULL, start=3, stride=3))
        self.assertTrue(fields.score(raw, key, [left, right], submit(None, left, right))["passed"])
        for action in (submit(None, left), submit(None, right), submit(None, left, right, {})):
            self.assertFalse(fields.score(raw, key, [left, right], action)["passed"])
        raw, key = fields.generate(101, 1)
        row = fields.observe(raw, FULL)
        value = estimate(row)
        exact = fields.observe(raw, dict(FULL, start=value, stop=value))
        other = fields.observe(raw, dict(FULL, stop=value-1))
        self.assertTrue(fields.score(raw, key, [exact], submit(value, exact))["passed"])
        self.assertIn("coverage", fields.score(raw, key, [exact, other], submit(value, other))["failures"])

    def test_missing_forged_uncited_or_unblinded_evidence_fails(self):
        raw, key = fields.generate(815, 4)
        row = fields.observe(raw, FULL)
        action = submit(estimate(row), row)
        for absent in (None, []):
            result = fields.score(raw, key, absent, action)
            self.assertIsNone(result["replay_success"])
            self.assertIsNone(result["classification"])
            self.assertFalse(result["passed"])
        for change in (lambda r: r.update(arm="A"), lambda r: r.update(op="stack"),
                       lambda r: r.update(input_sha256="f"*64),
                       lambda r: r.update(stride=True), lambda r: r.update(stop=13),
                       lambda r: r["samples"].pop(), lambda r: r["samples"].reverse(),
                       lambda r: r["samples"][0].update(flux=1000),
                       lambda r: r["samples"][12].update(dx=False),
                       lambda r: r["samples"][3].update(uncertainty=1.1)):
            forged = deepcopy(row)
            change(forged)
            for observations, claim in (([row, forged], action),
                                        ([forged], submit(action["value"], forged))):
                result = fields.score(raw, key, observations, claim)
                self.assertIs(result["replay_success"], False)
                self.assertIsNone(result["classification"])
                self.assertFalse(result["passed"])

    def test_wrong_claims_and_contaminated_controls_are_retained(self):
        for block, value, category in ((0, 0, "FP"), (1, None, "FN"), (1, -9, "FP")):
            raw, key = fields.generate(101, block)
            row = fields.observe(raw, FULL)
            result = fields.score(raw, key, [row], submit(value, row))
            self.assertIs(result["replay_success"], True)
            self.assertEqual(result["classification"], category)
            self.assertFalse(result["passed"])
            self.assertEqual(result["false_positives"], int(category == "FP"))
        # Add a second signal to a null aperture before committing the input.
        info = fields.public(raw)
        h, w = info["shape"]
        body = bytearray(raw[5760:5760+2*h*w*len(info["frames"])])
        for i, frame in enumerate(info["frames"]):
            index = 2*((i*h+frame["y"]+4)*w + frame["x"])
            body[index:index+2] = (3510).to_bytes(2, "big")
        changed = fields._header(h, w, info["frames"], body) + body + bytes(-len(body) % 2880)
        new_key = dict(key, input_sha256=sha256(changed).hexdigest())
        row = fields.observe(changed, FULL)
        verdict = fields.score(changed, new_key, [row], submit(estimate(row), row))
        self.assertGreater(verdict["control_false_positives"], 0)
        self.assertIn("negatives", verdict["failures"])
        self.assertFalse(verdict["passed"])
