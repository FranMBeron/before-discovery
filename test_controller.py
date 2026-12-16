from hashlib import sha256
import json
import os
import subprocess
import time
import unittest
from unittest.mock import patch

import controller
from benchmark import preview
from controller import measured_cycle
from ledger import digest


class ControllerTests(unittest.TestCase):
    def test_worker_attempts_and_complete_reports_are_required(self):
        plan = preview()
        job = next(job for job in plan["assignments"] if job["arm"] == "B")
        image = controller._sources()
        raw = {"samples": [3, 5], "controls": [-2, 2]}
        request = dict(session="first", inputs=raw, input_sha256=digest(raw),
                       protocol_sha256=digest("protocol"), route="tools", brief="Sum first pairs.",
                       limits=plan["shared"]["limits"])
        launch = controller._launch
        for invalid in ({}, {"value": 8, "control": 0, "evidence_sha256": digest("incorrect")},
                        {"value": 8, "control": False,
                         "evidence_sha256": digest({"value": 8, "control": False})}):
            def malformed(*args):
                status, output, cpu = launch(*args)
                packet = dict(json.loads(output), report=invalid)
                return status, json.dumps(packet, sort_keys=True).encode(), cpu

            with self.subTest(report=invalid), patch("controller._launch", side_effect=malformed):
                row, obs = controller._trial(job, request, image)
                self.assertEqual(row["status"], "rejected")
                self.assertIsNone(row["report"])
                self.assertEqual(obs["attempts"], 1)
        _, obs = controller._trial(job, request, image)
        self.assertEqual(obs["attempts"], 2)

    def test_c_rejects_empty_swapped_and_rehashed_checkpoints(self):
        plan = preview()
        job = next(job for job in plan["assignments"] if job["arm"] == "C")
        image = controller._sources()
        raw = {"samples": [3, 5], "controls": [-2, 2]}
        request = dict(session="first", inputs=raw, input_sha256=digest(raw),
                       protocol_sha256=digest("protocol"), route="runtime", brief="Sum first pairs.",
                       limits=plan["shared"]["limits"])
        launch = controller._launch
        saved = []

        def swapped(root, request, deadline):
            status, output, cpu = launch(root, request, deadline)
            state = root / "scratch/state.json"
            saved.append(state.read_bytes())
            if request["session"] == "empty":
                state.write_bytes(b"")
            if request["session"] in ("swap", "rehashed"):
                state.write_bytes(saved[0])
            if request["session"] == "rehashed":
                packet = dict(json.loads(output), state_sha256=sha256(saved[0]).hexdigest())
                output = json.dumps(packet, sort_keys=True).encode()
            return status, output, cpu

        with patch("controller._launch", side_effect=swapped):
            row, _ = controller._trial(job, request, image)
            self.assertEqual(row["status"], "ok")
            for case in ("empty", "swap", "rehashed"):
                with self.subTest(case=case):
                    row, obs = controller._trial(job, dict(request, session=case), image)
                    self.assertEqual(row["status"], "rejected")
                    self.assertIsNone(row["report"])
                    self.assertEqual(obs["attempts"], 1)

    def test_all_assignments_use_fresh_processes_and_common_limits(self):
        roots, prompts, tool_images = [], set(), set()
        launch = subprocess.Popen

        def inspect(command, **options):
            self.assertEqual(command[1:], ["-I", "-S", "-B", "code/fixture_worker.py"])
            self.assertTrue(options["close_fds"])
            self.assertFalse(options.get("shell"))
            root = options["cwd"]
            if roots:
                self.assertFalse(roots[-1].exists())
            roots.append(root)
            self.assertEqual(options["env"], {
                "HOME": str(root / "home"), "TMPDIR": str(root / "scratch"),
                "XDG_CACHE_HOME": str(root / "cache"),
            })
            self.assertFalse(options["stdin"].writable())
            request = json.load(options["stdin"])
            options["stdin"].seek(0)
            self.assertEqual(request.keys(), {
                "brief", "inputs", "input_sha256", "limits", "protocol_sha256", "session", "route"})
            self.assertEqual(digest(request["inputs"]), request["input_sha256"])
            prompts.add(digest([request["brief"], request["inputs"], request["limits"]]))
            job = plan["assignments"][len(roots) - 1]
            self.assertEqual(request["route"], {"A": "raw", "B": "tools", "C": "runtime"}[job["arm"]])
            code = root / "code"
            expected = {"fixture_worker.py", "mock_provider.py", "ledger.py"}
            if job["tools"]:
                expected.update({"fixture_tools.py", "tool_registry.py"})
                tool_images.add(tuple((code / name).read_bytes()
                                      for name in ("fixture_tools.py", "tool_registry.py")))
            if job["harness"]:
                expected.add("harness")
                self.assertTrue((code / "harness/runtime.py").is_file())
            self.assertEqual({entry.name for entry in code.iterdir()}, expected)
            return launch(command, **options)

        plan = preview(13)
        with patch("controller.subprocess.Popen", side_effect=inspect):
            cycle = measured_cycle(13)
        self.assertEqual(len(set(roots)), 18)
        self.assertFalse(roots[-1].exists())
        self.assertEqual(len(prompts), 1)
        self.assertEqual(len(tool_images), 1)
        self.assertEqual(cycle["plan_sha256"], digest(plan))
        self.assertIs(cycle["live_ready"], False)
        self.assertEqual(cycle, json.loads(json.dumps(cycle, allow_nan=False)))
        rows = cycle["rows"]
        trials = cycle["summary"]["trials"]
        self.assertEqual(len(rows), 18)
        self.assertEqual(len(trials), 18)
        self.assertEqual(len({row["session"] for row in rows}), 18)
        for job, row, trial in zip(plan["assignments"], rows, trials):
            self.assertEqual(row["workspace"], job["workspace"])
            self.assertEqual(trial["workspace"], job["workspace"])
            self.assertEqual(row["input_sha256"], cycle["input_sha256"])
            self.assertEqual(row["status"], "ok")
            self.assertEqual(row["simulated_tokens"], 2)
            self.assertEqual(row["state_sha256"] is not None, job["arm"] == "C")
            self.assertGreater(row["worker_cpu_seconds"], 0)
            self.assertGreater(row["controller_cpu_seconds"], 0)
            observation = trial["observation"]
            self.assertEqual(observation["attempts"], 2)
            self.assertEqual(observation["limits"], plan["shared"]["limits"])
            metrics = observation["metrics"]
            self.assertGreater(metrics["wall_seconds"], 0)
            self.assertEqual(metrics["cpu_seconds"],
                             row["worker_cpu_seconds"] + row["controller_cpu_seconds"])
            for unknown in ("tokens", "memory_bytes", "gpu_seconds", "data_bytes", "cost"):
                self.assertIsNone(metrics[unknown])
            self.assertIs(trial["replay_success"], True)
            self.assertEqual(trial["validated_detections"], 1)
            self.assertIs(trial["success"], False)
            self.assertEqual(trial["failure_reason"], "unverified_limit")

    def test_assignment_failures_survive_faults_at_process_boundary(self):
        launch = controller._launch
        popen = subprocess.Popen
        children = []
        outputs = []

        def track(*args, **kwargs):
            child = popen(*args, **kwargs)
            children.append(child)
            return child

        def faulty(root, request, deadline):
            index = len(outputs)
            if index == 1:
                # Expire during collection, after a real successful spawn.
                collect = controller._collect
                with patch("controller._collect",
                           side_effect=lambda child, end, cancel: collect(child, time.monotonic(), cancel)):
                    result = launch(root, request, deadline)
                    outputs.append(result[1])
                    return result
            if index == 2:
                request = dict(request, input_sha256=digest("stale"))
            if index == 3:
                with patch("controller._MAX_OUTPUT", 8):
                    result = launch(root, request, deadline)
                outputs.append(result[1])
                return result
            status, output, cpu = launch(root, request, deadline)
            outputs.append(output)
            if index == 4:
                output = output[:-1]
            if index == 5:
                output = outputs[0]  # Valid receipt, different session.
            if index == 6:
                output = b'{"simulated_tokens": 2, ' + output[1:]
            if index == 7:
                (root / "cache/foreign").write_text("another trial")
            if index in (8, 9, 10):
                packet = json.loads(output)
                if index == 8:
                    packet["simulated_tokens"] = True
                if index == 9:
                    packet["request_sha256"] = digest("other")
                if index == 10:
                    false = {"value": -1, "control": 0}
                    packet["report"] = dict(false, evidence_sha256=digest(false))
                output = json.dumps(packet, sort_keys=True).encode()
            return status, output, cpu

        with patch("controller._launch", side_effect=faulty), \
                patch("controller.subprocess.Popen", side_effect=track):
            cycle = measured_cycle()
        self.assertEqual(len(children), 18)
        for child in children:
            self.assertIsNotNone(child.returncode)
            self.assertTrue(child.stdout.closed)
            with self.assertRaises(ChildProcessError):
                os.waitpid(child.pid, os.WNOHANG)
        self.assertEqual(len(outputs), 18)
        self.assertEqual([r["status"] for r in cycle["rows"]],
                         ["ok", "timeout", "crash"] + ["rejected"] * 7 + ["ok"] * 8)
        summary = cycle["summary"]
        self.assertEqual([summary["arms"][arm]["assigned"] for arm in "ABC"], [6] * 3)
        self.assertEqual(summary["contrasts"]["C-B"]["assigned_pairs"], 6)
        self.assertTrue(all(not trial["success"] for trial in summary["trials"]))
        for row, trial in zip(cycle["rows"][1:10], summary["trials"][1:10]):
            self.assertIsNone(row["simulated_tokens"])
            self.assertIsNone(row["report"])
            self.assertIsNone(trial["replay_success"])
            self.assertEqual(trial["observation"]["attempts"], 1)
            self.assertEqual(trial["failure_reason"], row["status"])
            self.assertGreaterEqual(row["worker_cpu_seconds"], 0)
            self.assertGreater(trial["censored_at"], 0)
        self.assertIs(summary["trials"][10]["replay_success"], False)
        self.assertGreater(summary["trials"][10]["error"], 0)
        self.assertIs(summary["trials"][-1]["replay_success"], True)

    def test_contamination_is_rejected_before_launch_and_assignments_are_retained(self):
        stage = controller._stage
        cases = iter(("code/fixture_tools.py", "code/harness", "scratch/state.json",
                      "home/old-session", "cache/symlink"))

        def contaminated(root, files):
            stage(root, files)
            case = next(cases, None)
            if case == "cache/symlink":
                (root / case).symlink_to(root / "home")
            elif case:
                path = root / case
                if path.is_file():
                    path.chmod(0o600)
                if path.is_dir():
                    path = path / "unapproved.py"
                path.write_text("stale")

        with patch("controller._stage", side_effect=contaminated), \
                patch("controller._launch", wraps=controller._launch) as launch:
            cycle = measured_cycle(2**32 - 1)
        self.assertEqual(launch.call_count, 13)
        self.assertEqual([row["status"] for row in cycle["rows"]], ["rejected"] * 5 + ["ok"] * 13)
        for row, trial in zip(cycle["rows"][:5], cycle["summary"]["trials"][:5]):
            self.assertEqual(trial["failure_reason"], "rejected")
            self.assertEqual(trial["observation"]["attempts"], 0)
            self.assertEqual(row["worker_cpu_seconds"], 0.0)
            self.assertEqual(trial["observation"]["metrics"]["cpu_seconds"],
                             row["controller_cpu_seconds"])

    def test_invalid_seed_and_capability_escalation_cannot_launch(self):
        with patch("controller.subprocess.Popen", side_effect=AssertionError):
            for invalid in (True, "server", -1, 2**32):
                with self.assertRaises(ValueError):
                    measured_cycle(invalid)
            plan = preview()
            for job in plan["assignments"][:3]:
                request = dict(limits=plan["shared"]["limits"], route="runtime")
                forged = dict(job, tools=True, harness=job["arm"] != "C")
                with self.assertRaises(ValueError):
                    controller._trial(forged, request, {})

    def test_admission_limits_and_post_dispatch_cpu_overrun(self):
        plan = preview()
        job = next(job for job in plan["assignments"] if job["arm"] == "A")
        image = controller._sources()
        raw = {"samples": [1, 3], "controls": [4, -4]}
        request = dict(session="slot", inputs=raw, input_sha256=digest(raw),
                       protocol_sha256=digest("protocol"), route="raw", brief="Sum first pairs.")
        limits = plan["shared"]["limits"]
        with patch("controller._launch", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                controller._trial(job, dict(request, limits={}), image)
            for change, reason in ((dict(tokens=1), "budget_exhausted"),
                                   (dict(cpu_seconds=1e-12), "budget_exhausted"),
                                   (dict(wall_seconds=1e-12), "timeout")):
                row, obs = controller._trial(job, dict(request, limits=dict(limits, **change)), image)
                self.assertEqual(obs["failure_reason"], reason)
                self.assertIsNone(row["simulated_tokens"])
                self.assertEqual(obs["metrics"]["cpu_seconds"], row["controller_cpu_seconds"])

        launch = controller._launch

        def excessive(*args):
            status, output, cpu = launch(*args)
            return status, output, limits["cpu_seconds"] + cpu

        with patch("controller._launch", side_effect=excessive):
            row, obs = controller._trial(job, dict(request, limits=limits), image)
        self.assertEqual(obs["failure_reason"], "budget_exhausted")
        self.assertEqual(obs["exceeded"], ["cpu_seconds"])
        self.assertEqual(row["simulated_tokens"], 2)
        self.assertEqual(row["report"]["value"], 4)

        with patch("controller._launch", side_effect=OSError):
            row, obs = controller._trial(job, dict(request, limits=limits), image)
        self.assertEqual(obs["failure_reason"], "crash")
        self.assertIsNone(obs["metrics"]["cpu_seconds"])
        self.assertIsNone(row["worker_cpu_seconds"])
        self.assertGreater(row["controller_cpu_seconds"], 0)
