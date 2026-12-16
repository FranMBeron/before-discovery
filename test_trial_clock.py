"""Time boundaries for the measured controller using real temporary workers."""
import unittest
from unittest.mock import patch

import controller
import sky_check
from ledger import digest


class TrialClockTests(unittest.TestCase):
    def setUp(self):
        plan, self.image, common, *_ = controller._sky_fixture(42, True)
        self.job = next(j for j in plan["assignments"] if j["arm"] == "C")
        self.request = dict(common, session=digest("timing"), route="runtime")

    def test_external_verification_cannot_consume_participant_deadline_or_cpu(self):
        delays = [0, 0]
        check = sky_check.verify_checkpoint
        clock = controller.time.monotonic
        cpu = controller.time.thread_time

        def slow(*args):
            delays[:] = [121, 126]
            return check(*args)

        with patch("controller.time.monotonic", side_effect=lambda: clock() + delays[0]), \
                patch("controller.time.thread_time", side_effect=lambda: cpu() + delays[1]), \
                patch("sky_check.verify_checkpoint", side_effect=slow) as verified:
            row, obs = controller._trial(self.job, self.request, self.image)
        verified.assert_called_once()
        self.assertEqual(row["status"], "ok")
        self.assertEqual(obs["exceeded"], [])
        self.assertLess(row["wall_seconds"], 120)
        self.assertLess(obs["metrics"]["cpu_seconds"], 120)
        self.assertGreaterEqual(row["verification"]["wall_seconds"], 121)
        self.assertGreaterEqual(row["verification"]["cpu_seconds"], 126)
        self.assertEqual(row["deadline"], row["start"] + 120)
        self.assertEqual(row["terminal_cause"], "submitted")

    def test_participant_setup_is_charged_before_launch(self):
        now = [5.]
        stage = controller._stage

        def expensive(*args):
            stage(*args)
            now[0] += 121

        with patch("controller.time.monotonic", side_effect=lambda: now[0]), \
                patch("controller._stage", side_effect=expensive), \
                patch("controller._launch", side_effect=AssertionError):
            row, obs = controller._trial(self.job, self.request, self.image)
        self.assertEqual(row["status"], "timeout")
        self.assertEqual(obs["metrics"]["wall_seconds"], 121)
        self.assertEqual(obs["attempts"], 0)

    def test_individual_worker_receipts_and_charges(self):
        for job in self.setup_jobs():
            route = controller._ROUTES[job["arm"]]
            row, obs = controller._trial(job, dict(self.request, route=route), self.image)
            self.assertEqual(row["status"], "ok")
            expected = ["provider", "tool" if job["tools"] else "coding"] * 2
            self.assertEqual([x["kind"] for x in row["calls"]], expected)
            self.assertEqual([x["tokens"] for x in row["calls"]], [2, 0, 2, 0])
            self.assertEqual(len({x["action"] for x in row["calls"]}), 4)
            self.assertEqual([e["kind"] for e in obs["events"]],
                             ["setup", *expected, "orchestration", "finish"])
            self.assertEqual(obs["attempts"], 4)

    def setup_jobs(self):
        return controller.preview()["assignments"][:3]

    def test_cancel_before_spawn_and_during_collection(self):
        import subprocess
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import time

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch("controller.subprocess.Popen", side_effect=AssertionError):
                with self.assertRaises(controller._Cancelled):
                    controller._launch(root, self.request, time.monotonic() + 2, cancel=lambda: True)
            real = subprocess.Popen
            children = []

            def started(*args, **kwargs):
                child = real(*args, **kwargs)
                children.append(child)
                return child

            with patch("controller.subprocess.Popen", side_effect=started):
                result = controller._launch(root, self.request, time.monotonic() + 2,
                                            cancel=lambda: bool(children))
            self.assertEqual(result[:2], ("interrupted", b""))
            self.assertIsNotNone(children[0].returncode)
            self.assertTrue(children[0].stdout.closed)

    def test_identical_participant_intervals_with_and_without_delayed_checkpoint(self):
        # Launch both real workers and independently verify both checkpoints.
        # Fix only the incoming meter readings to compare exact charged totals.
        launch = controller._launch
        check = sky_check.verify_checkpoint
        actual = controller.time
        observations = []
        for delay in (0, 121):
            wall, cpu = [10.], [2.]

            def measured(root, request, deadline):
                with patch.object(controller, "time", actual):
                    status, output, _ = launch(root, request, actual.monotonic() + 120)
                wall[0] += 5
                cpu[0] += .25
                return status, output, .75

            def verify(*args):
                wall[0] += delay
                cpu[0] += delay
                return check(*args)

            with patch.object(controller, "time") as clock, \
                    patch.object(controller, "_launch", side_effect=measured), \
                    patch.object(sky_check, "verify_checkpoint", side_effect=verify) as verified:
                clock.monotonic.side_effect = lambda: wall[0]
                clock.thread_time.side_effect = lambda: cpu[0]
                row, observation = controller._trial(self.job, self.request, self.image)
            verified.assert_called_once()
            self.assertEqual(row["status"], "ok")
            self.assertEqual(row["verification"], {"wall_seconds": delay, "cpu_seconds": delay})
            self.assertEqual(observation["metrics"]["wall_seconds"], 5)
            self.assertEqual(observation["metrics"]["cpu_seconds"], 1)
            observations.append((observation["metrics"], row["simulated_tokens"], row["deadline"]))
        self.assertEqual(*observations)
