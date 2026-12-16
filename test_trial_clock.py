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
        self.assertEqual(row["deadline"] - row["start"], 120)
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
