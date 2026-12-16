"""Offline integration checks. Only the test oracle receives generation labels."""
from importlib.util import find_spec
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness.planning import Policy
from harness.runtime import Runtime
from ledger import digest
from sky_task import OffsetPlanner, SkyDomain, drive
from synthetic_fits import roundtrip
from synthetic_sky import make_scene, sky_tools


def _runtime(path, tools, resume=False):
    return Runtime(path, "private", digest("sky-pipeline.v1"), tools, 30,
                   Policy(5, 4096, 3), domain=SkyDomain(), resume=resume)


def _snapshot(runtime):
    return [runtime.status, runtime.stop_reason, runtime.steps, runtime.remaining,
            runtime.context, runtime.result]


def _replay():
    tools = sky_tools(json.loads(Path("scene.json").read_text()))
    with patch.object(tools, "execute", side_effect=AssertionError), \
         patch.object(OffsetPlanner, "propose", side_effect=AssertionError):
        runtime = _runtime(Path("state.json"), tools, resume=True)
        drive(runtime, OffsetPlanner(tools.input_sha256))
        print(json.dumps(_snapshot(runtime)))


class PipelineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _exercise(self, scene, folder, *, fits=False):
        if fits:
            restored, positions = roundtrip(scene)
        else:
            restored = json.loads(json.dumps(scene))
        b, c = sky_tools(scene), sky_tools(restored)
        self.assertIsNot(b, c)
        self.assertEqual(b.input_sha256, digest(scene))
        self.assertEqual(c.input_sha256, b.input_sha256)
        self.assertEqual(c.registry_sha256, b.registry_sha256)
        self.assertEqual(c.implementation_sha256, b.implementation_sha256)
        for i in range(len(scene["frames"])):
            args = dict(input_sha256=b.input_sha256, frame=i)
            for name in ("project.v1", "mask.v1", "background.v1"):
                result = b.execute(name, args)
                self.assertEqual(result, c.execute(name, args))
                if name == "project.v1" and fits:
                    self.assertAlmostEqual(result["x"], positions[i][0])
                    self.assertAlmostEqual(result["y"], positions[i][1])

        path = folder / "state.json"
        runtime = _runtime(path, c)
        drive(runtime, OffsetPlanner(c.input_sha256))
        rows = json.loads(path.read_text())["records"]
        self.assertEqual(len(rows), len({r["key"] for r in rows}))
        self.assertEqual(runtime.remaining, 30 - sum(row["used"] for row in rows))
        self.assertEqual(runtime.remaining, 22)
        memory = {obj["key"]: obj for obj in map(json.loads, runtime.context.splitlines())}
        refs, attempts = [], []
        for i, plan in enumerate(rows[::2]):
            payload = plan["proposal"]
            self.assertEqual(set(payload), {"context", "remaining", "input_sha256"})
            self.assertEqual(payload["input_sha256"], b.input_sha256)
            self.assertLessEqual(len(payload["context"].encode()), 4096)
            visible = [obj["ref"] for obj in map(json.loads, payload["context"].splitlines())
                       if obj["type"] == "observation"]
            self.assertEqual(visible, refs[::-1])
            decision = plan["receipt"]["proposal"]
            self.assertEqual(decision["refs"], visible)
            if "abstain" in decision:
                self.assertIs(plan, rows[-1])
                self.assertEqual(runtime.stop_reason, decision["abstain"])
                break

            tool = rows[2*i+1]
            self.assertEqual(tool["proposal"], decision)
            self.assertEqual(decision["name"], "stack.v1")
            args = decision["arguments"]
            attempts.append(args["dx"])
            expected = b.execute("stack.v1", args)
            self.assertEqual(tool["receipt"], {"result": expected})
            if tool is rows[-1]:
                self.assertEqual(runtime.result, expected)
            observation = memory[f"tool-{i}"]
            self.assertEqual(observation["artifact_sha256"], digest(expected))
            self.assertEqual(json.loads(observation["summary"]),
                             dict(expected, dx=args["dx"], dy=args["dy"]))
            hypothesis = memory[f"plan-{i}"]
            self.assertEqual(hypothesis["refs"], decision["refs"])
            self.assertEqual(hypothesis["resolution_refs"], [observation["ref"]])
            self.assertEqual(hypothesis["supported"], expected["flux"] / expected["uncertainty"] >= 15)
            refs.append(observation["ref"])
        self.assertEqual(len(set(refs)), runtime.steps)
        return runtime, attempts

    def _matrix(self, fits):
        cases = [
            # seed, size, frame count, noise, injection offset, flux, expected terminal offset
            (113, 29, 6, 1., 4, 35., 4),
            (313, 32, 7, 2., -4, 70., -4),
            (441, 51, 8, 80., 4, 35., None),
            (842, 30, 6, 1.2, None, 35., None),
        ]
        for seed, size, frames, noise, dx, flux, expected in cases:
            with self.subTest(seed=seed, fits=fits), tempfile.TemporaryDirectory(dir=self.root) as folder:
                scene = make_scene(seed, size=size, frames=frames, noise=noise, dx=dx or 0,
                                   injected=dx is not None, flux=flux)
                # Compare all non-pixel data against the opposite injection condition.
                twin = make_scene(seed, size=size, frames=frames, noise=noise,
                                  injected=dx is None, flux=flux)
                for frame, control in zip(scene["frames"], twin["frames"]):
                    self.assertNotEqual(frame["pixels"], control["pixels"])
                    control["pixels"] = frame["pixels"]
                self.assertEqual(scene, twin)
                runtime, attempts = self._exercise(scene, Path(folder), fits=fits)
                if expected is None:
                    self.assertEqual(attempts, [0, 2, -2])
                    self.assertEqual(runtime.status, "abstained")
                    self.assertIsNone(runtime.result)
                else:
                    self.assertEqual(attempts, [0, 2, -2, expected])
                    self.assertEqual(runtime.status, "complete")
                    self.assertAlmostEqual(runtime.result["flux"], flux,
                                           delta=4 * runtime.result["uncertainty"])

    def test_array_pipeline(self):
        self._matrix(False)

    @unittest.skipUnless(find_spec("astropy"), "optional Astropy unavailable")
    def test_fits_pipeline(self):
        self._matrix(True)

    def test_counterfactual_direction_and_fresh_process_replay(self):
        scene = make_scene(113, size=29, frames=6, dx=4, flux=35.)
        runtime, _ = self._exercise(scene, self.root)
        state = (self.root / "state.json").read_bytes()
        request = json.loads(state)["records"][6]["proposal"]
        planner = OffsetPlanner(request["input_sha256"])
        chosen, _ = planner.propose(request["context"], 3, completed=3)
        self.assertEqual(chosen["arguments"]["dx"], 4)

        # Change only the two measured signals in a disposable copy of the
        # planner input. Never submit the counterfactual as worker evidence.
        records = list(map(json.loads, request["context"].splitlines()))
        samples = {r["key"]: r for r in records if r["type"] == "observation"}
        right, left = (json.loads(samples[k]["summary"]) for k in ("tool-1", "tool-2"))
        right["flux"], left["flux"] = left["flux"], right["flux"]
        samples["tool-1"]["summary"] = json.dumps(right)
        samples["tool-2"]["summary"] = json.dumps(left)
        changed, _ = planner.propose("\n".join(map(json.dumps, records)), 3, completed=3)
        self.assertEqual(changed, dict(chosen, arguments=dict(chosen["arguments"], dx=-4)))

        (self.root / "scene.json").write_text(json.dumps(scene))
        replay = subprocess.run([
            sys.executable, "-I", "-B", "-S", "-c",
            "import sys; sys.path.insert(0, sys.argv[1]); from test_sky_pipeline import _replay; _replay()",
            str(Path(__file__).resolve().parent),
        ], cwd=self.root, env={"HOME": str(self.root), "TMPDIR": str(self.root)},
            capture_output=True, text=True, timeout=15, check=True)
        self.assertEqual(json.loads(replay.stdout), _snapshot(runtime))
        self.assertEqual((self.root / "state.json").read_bytes(), state)
