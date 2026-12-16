"""Process-level parity and replay checks using generated arrays only."""
from copy import deepcopy
from hashlib import sha256
import json
import math
from statistics import median
import subprocess
import unittest
from unittest.mock import patch

from benchmark import preview
import controller
from ledger import digest
from synthetic_sky import make_scene


SEED = 42


def _aperture(scene, dx):
    """Independent arithmetic for this fixed five-frame, fully covered fixture."""
    signal = variance = 0.
    for i, frame in enumerate(scene["frames"]):
        plane = frame["pixels"]
        good = [v for row, mask in zip(plane, frame["mask"])
                for v, bad in zip(row, mask) if not bad]
        level = median(good)
        sigma = 1.4826 * median(abs(v - level) for v in good)
        # In this 25x25 fixture the supplied track crosses y=12 at x=10..14.
        center = 10 + i + dx
        signal += sum(sum(row[center - 1:center + 2]) for row in plane[11:14]) - 9 * level
        variance += 9 * sigma**2
    return {"flux": signal / 5, "uncertainty": math.sqrt(variance) / 5}


class MeasuredSkyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = preview(SEED)
        cls.cycles, cls.traces, cls.checkpoints = {}, {}, {}
        launch = subprocess.Popen
        dispatch = controller._launch

        def capture_state(root, request, deadline):
            result = dispatch(root, request, deadline)
            state = root / "scratch/state.json"
            if state.exists():
                cls.checkpoints[request["session"]] = state.read_bytes()
            return result

        for injected in (True, False):
            trace = []

            def inspect(command, **options):
                stream = options["stdin"]
                request = json.load(stream)
                stream.seek(0)
                root = options["cwd"]
                code = root / "code"
                staged = {p.name: digest(p.read_text()) if p.is_file() else None
                          for p in code.iterdir()}
                trace.append((root, command[1:], stream.writable(), request, staged, options["env"]))
                return launch(command, **options)

            with patch("controller.subprocess.Popen", side_effect=inspect), \
                    patch("controller._launch", side_effect=capture_state):
                cls.cycles[injected] = controller.measured_sky_cycle(SEED, injected=injected)
            cls.traces[injected] = trace

    def test_fresh_workers_expose_only_assigned_sources_and_unlabelled_inputs(self):
        roots, sessions, briefs, images = set(), set(), set(), set()
        for injected, trace in self.traces.items():
            self.assertEqual(len(trace), 18)
            scene = make_scene(SEED, size=25, frames=5, flux=60., injected=injected)
            rows = self.cycles[injected]["rows"]
            for job, row, entry in zip(self.plan["assignments"], rows, trace):
                root, command, writable, request, staged, env = entry
                roots.add(root)
                self.assertFalse(root.exists())
                self.assertFalse(writable)
                self.assertEqual(env, {"HOME": str(root / "home"), "TMPDIR": str(root / "scratch"),
                                       "XDG_CACHE_HOME": str(root / "cache")})
                self.assertEqual(command, ["-I", "-S", "-B", "code/fixture_worker.py"])
                self.assertEqual(set(request), {"session", "route", "task", "brief", "inputs",
                                                "input_sha256", "protocol_sha256", "limits"})
                self.assertEqual(request["task"], "sky-pair.v1")
                self.assertEqual(request["route"], {"A": "raw", "B": "tools", "C": "runtime"}[job["arm"]])
                self.assertEqual(request["inputs"], scene)
                self.assertEqual(request["input_sha256"], digest(scene))
                self.assertEqual(row["request_sha256"], digest(request))
                self.assertEqual(request["limits"], self.plan["shared"]["limits"])
                sessions.add(request["session"])
                briefs.add(request["brief"])
                expected = {"fixture_worker.py", "sky_worker.py", "mock_provider.py", "ledger.py"}
                if job["tools"]:
                    expected.update({"synthetic_sky.py", "tool_registry.py"})
                    images.add((staged["synthetic_sky.py"], staged["tool_registry.py"]))
                if job["harness"]:
                    expected.update({"harness", "sky_task.py"})
                self.assertEqual(set(staged), expected)
        self.assertEqual(len(roots), 36)
        self.assertEqual(len(sessions), 36)
        self.assertEqual(len(briefs), 1)
        self.assertEqual(len(images), 1)

    def test_only_c_has_a_two_step_checkpoint_bound_to_its_measurements(self):
        self.assertEqual(len(self.checkpoints), 12)
        for snapshot in self.cycles.values():
            for row in snapshot["rows"]:
                if row["arm"] != "C":
                    self.assertNotIn(row["session"], self.checkpoints)
                    continue
                state = self.checkpoints[row["session"]]
                self.assertEqual(row["state_sha256"], sha256(state).hexdigest())
                body = json.loads(state)
                self.assertEqual(body["trial_id"], row["session"])
                self.assertEqual(body["input_sha256"], row["input_sha256"])
                history = body["records"]
                self.assertEqual([item["used"] for item in history], [2, 0, 2, 0])
                for i, dx in enumerate((6, 0)):
                    plan, tool = history[2 * i:2 * i + 2]
                    action = plan["receipt"]["proposal"]
                    self.assertEqual(tool["proposal"], action)
                    self.assertEqual(action["name"], "stack.v1")
                    self.assertEqual(action["arguments"],
                                     dict(input_sha256=row["input_sha256"], dx=dx, dy=0))
                    self.assertEqual(tool["receipt"], {"result": row["measurements"][i]})
                context = history[2]["proposal"]["context"]
                evidence = [item for item in map(json.loads, context.splitlines())
                            if item["type"] == "observation"]
                self.assertEqual(len(evidence), 1)
                self.assertEqual(evidence[0]["key"], "tool-0")
                self.assertEqual(evidence[0]["artifact_sha256"], digest(row["measurements"][0]))
                self.assertEqual(history[1]["proposal"]["refs"], [])
                self.assertEqual(history[3]["proposal"]["refs"], [evidence[0]["ref"]])

    def test_measurements_labels_and_costs_remain_distinct(self):
        for injected, snapshot in self.cycles.items():
            self.assertEqual(snapshot["mode"], "measured-sky-check")
            self.assertIs(snapshot["live_ready"], False)
            self.assertEqual(snapshot["plan_sha256"], digest(self.plan))
            self.assertEqual(snapshot["summary"]["task"], "sky-pair.v1")
            scene = make_scene(SEED, size=25, frames=5, flux=60., injected=injected)
            expected = [_aperture(scene, dx) for dx in (6, 0)]
            self.assertEqual(snapshot["input_sha256"], digest(scene))
            rows, trials = snapshot["rows"], snapshot["summary"]["trials"]
            self.assertEqual((len(rows), len(trials)), (18, 18))
            self.assertEqual(snapshot["rows_sha256"], digest(rows))
            for job, row, trial in zip(self.plan["assignments"], rows, trials):
                with self.subTest(injected=injected, workspace=job["workspace"]):
                    self.assertEqual(row["workspace"], job["workspace"])
                    self.assertEqual(trial["workspace"], job["workspace"])
                    self.assertEqual(row["status"], "ok")
                    self.assertEqual(row["simulated_tokens"], 4)
                    self.assertEqual(row["state_sha256"] is not None, job["harness"])
                    self.assertEqual(row["input_sha256"], snapshot["input_sha256"])
                    control, target = row["measurements"]
                    for sample, oracle in zip((control, target), expected):
                        self.assertEqual(set(sample), {"flux", "uncertainty", "unit"})
                        self.assertEqual(sample["unit"], "adu")
                        self.assertTrue(math.isfinite(sample["flux"]))
                        self.assertTrue(math.isfinite(sample["uncertainty"]))
                        self.assertGreater(sample["uncertainty"], 0)
                        for field in ("flux", "uncertainty"):
                            self.assertAlmostEqual(sample[field], oracle[field])
                    evidence = {"control": int(control["flux"] / control["uncertainty"] >= 15),
                                "value": int(target["flux"] / target["uncertainty"] >= 15)}
                    self.assertEqual(evidence, {"value": int(injected), "control": 0})
                    self.assertEqual(row["report"], dict(evidence, evidence_sha256=digest(evidence)))
                    self.assertEqual((trial["error"], trial["false_positives"]), (0, 0))
                    self.assertIs(trial["replay_success"], True)
                    self.assertIs(trial["success"], False)
                    self.assertEqual(trial["failure_reason"], "unverified_limit")
                    observation = trial["observation"]
                    self.assertEqual(observation["attempts"], 1)
                    self.assertEqual(observation["limits"], self.plan["shared"]["limits"])
                    metrics = observation["metrics"]
                    self.assertEqual(metrics["wall_seconds"], row["wall_seconds"])
                    self.assertEqual(metrics["cpu_seconds"],
                                     row["worker_cpu_seconds"] + row["controller_cpu_seconds"])
                    for key in ("tokens", "cost", "memory_bytes", "data_bytes", "gpu_seconds"):
                        self.assertIsNone(metrics[key])

    def test_replay_cannot_change_seed_or_injection_condition_or_call_a_worker(self):
        with patch("controller.subprocess.Popen", side_effect=AssertionError), \
                patch("mock_provider.ScriptedProvider.propose", side_effect=AssertionError), \
                patch("tool_registry.ToolRegistry.execute", side_effect=AssertionError):
            for injected, original in self.cycles.items():
                saved = json.loads(json.dumps(original, allow_nan=False))
                self.assertIsNone(controller.verify_measured_sky(saved, SEED, injected=injected))
                self.assertEqual(saved, original)
                with self.assertRaises(ValueError):
                    controller.verify_measured_sky(saved, SEED, injected=not injected)
                with self.assertRaises(ValueError):
                    controller.verify_measured_sky(saved, SEED + 1, injected=injected)
                with self.assertRaises(ValueError):
                    controller.verify_measured(saved, SEED)

    def test_rehashed_receipts_cannot_move_between_two_c_assignments(self):
        # Both workers saw the same scene and produced the same measurements.
        # Swapping receipts preserves uniqueness and the aggregate scores.
        for fields in (("session", "request_sha256"), ("state_sha256",),
                       ("session", "request_sha256", "state_sha256")):
            with self.subTest(fields=fields):
                edited = deepcopy(self.cycles[True])
                first, second = [r for r in edited["rows"] if r["arm"] == "C"][:2]
                self.assertNotEqual(first["workspace"], second["workspace"])
                self.assertEqual(first["measurements"], second["measurements"])
                for field in fields:
                    self.assertNotEqual(first[field], second[field])
                    first[field], second[field] = second[field], first[field]
                edited["rows_sha256"] = digest(edited["rows"])
                with self.assertRaises(ValueError):
                    controller.verify_measured_sky(edited, SEED)

    def test_rehashed_measurement_and_score_mutations(self):
        original = self.cycles[True]
        changes = (
            lambda row: row.update(measurements=None),
            lambda row: row["measurements"].reverse(),
            lambda row: row["measurements"][1].update(unit="Jy"),
            lambda row: row["measurements"][1].update(uncertainty=0.),
            lambda row: row["measurements"][0].update(flux=True),
            lambda row: row["measurements"][1].update(flux=59.9),
            lambda row: row.update(measurements=self.cycles[False]["rows"][0]["measurements"]),
            lambda row: row.update(simulated_tokens=2),
            lambda row: row.update(report={"control": 0, "value": 0,
                                           "evidence_sha256": digest({"control": 0, "value": 0})}),
        )
        for i, mutate in enumerate(changes):
            with self.subTest(case=i):
                edited = deepcopy(original)
                mutate(edited["rows"][i])
                edited["rows_sha256"] = digest(edited["rows"])
                with self.assertRaises(ValueError):
                    controller.verify_measured_sky(edited, SEED)
        edited = deepcopy(original)
        edited["summary"]["trials"][0].update(success=True, failure_reason=None)
        with self.assertRaises(ValueError):
            controller.verify_measured_sky(edited, SEED)
