"""Fault injection around real, temporary offline fixture processes."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import UUID

from benchmark import preview
import controller
from ledger import digest


class ControllerFaultTests(unittest.TestCase):
    def setUp(self):
        plan = preview()
        self.job = next(job for job in plan["assignments"] if job["arm"] == "A")
        self.image = controller._sources()
        inputs = {"samples": [3, 4], "controls": [1, -1]}
        self.request = dict(session="invented", route="raw", inputs=inputs,
                            input_sha256=digest(inputs), protocol_sha256=digest("fixture"),
                            limits=plan["shared"]["limits"], brief="Sum both pairs.")

    def trial(self):
        return controller._trial(self.job, self.request, self.image)

    def test_repeated_uuid_does_not_authorize_a_previous_receipt_for_the_same_arm(self):
        launch = controller._launch
        first_by_route = {}

        def duplicate(root, request, deadline):
            status, data, cpu = launch(root, request, deadline)
            self.assertEqual(status, "ok")
            return status, first_by_route.setdefault(request["route"], data), cpu

        with patch("controller.uuid4", return_value=UUID(int=7)), \
                patch("controller._launch", side_effect=duplicate):
            cycle = controller.measured_cycle(3)
        self.assertEqual(len(first_by_route), 3)
        rows = cycle["rows"]
        trials = cycle["summary"]["trials"]
        self.assertEqual((len(rows), len(trials)), (18, 18))
        self.assertEqual(len({row["session"] for row in rows}), 18)
        self.assertEqual([row["status"] for row in rows], ["ok"] * 3 + ["rejected"] * 15)
        for row, trial in zip(rows[3:], trials[3:]):
            self.assertIsNone(row["report"])
            self.assertEqual(trial["failure_reason"], "rejected")
            self.assertIsNone(trial["replay_success"])

    def test_identical_source_with_a_shared_inode_is_rejected_before_dispatch(self):
        stage = controller._stage
        with TemporaryDirectory() as outside:
            def contaminated(root, files):
                stage(root, files)
                os.link(root / "code/ledger.py", Path(outside) / "other-workspace.py")

            with patch("controller._stage", side_effect=contaminated), \
                    patch("controller._launch", wraps=controller._launch) as launch:
                row, observation = self.trial()
            launch.assert_not_called()
            self.assertEqual(row["status"], "rejected")
            self.assertEqual(observation["attempts"], 0)

    def test_invalid_worker_cpu_is_unknown_and_cannot_validate_a_report(self):
        launch = controller._launch
        for invalid in (float("nan"), float("inf"), -1.0, False, None):
            def invalid_usage(*args):
                status, data, _ = launch(*args)
                self.assertEqual(status, "ok")
                return status, data, invalid

            with self.subTest(cpu=invalid), patch("controller._launch", side_effect=invalid_usage):
                row, observation = self.trial()
                self.assertEqual(row["status"], "rejected")
                self.assertIsNone(row["worker_cpu_seconds"])
                self.assertIsNone(row["report"])
                self.assertEqual(observation["attempts"], 1)
                self.assertIsNone(observation["metrics"]["cpu_seconds"])
                self.assertGreater(row["controller_cpu_seconds"], 0)

    def test_process_creation_failure_is_not_a_worker_attempt(self):
        with patch("controller.subprocess.Popen", side_effect=FileNotFoundError) as popen:
            row, observation = self.trial()
        popen.assert_called_once()
        self.assertEqual(row["status"], "crash")
        self.assertEqual(observation["attempts"], 0)
        self.assertEqual(row["worker_cpu_seconds"], 0.0)
        self.assertGreater(row["controller_cpu_seconds"], 0)
        self.assertEqual(observation["metrics"]["cpu_seconds"], row["controller_cpu_seconds"])
        self.assertIsNone(row["report"])
