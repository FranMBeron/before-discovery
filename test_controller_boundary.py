"""Additional process-boundary regressions over invented arithmetic inputs."""
import unittest
from unittest.mock import patch
from uuid import UUID

from benchmark import preview
import controller
from ledger import digest


class ControllerBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.plan = preview(3)
        self.image = controller._sources()

    def trial(self, arm, **changes):
        job = next(j for j in self.plan["assignments"] if j["arm"] == arm)
        inputs = {"samples": [1, 6, 4], "controls": [2, -2, 6]}
        request = dict(route={"A": "raw", "B": "tools", "C": "runtime"}[arm],
                       session=digest(job["workspace"]), protocol_sha256=digest("fixture"),
                       brief="Sum first pairs.", inputs=inputs, input_sha256=digest(inputs),
                       limits=dict(self.plan["shared"]["limits"], **changes))
        return controller._trial(job, request, self.image)

    def test_repeated_uuid_cannot_reuse_receipts_across_identically_seeded_cycles(self):
        launch = controller._launch
        originals = []

        def save(*args):
            status, data, cpu = launch(*args)
            self.assertEqual(status, "ok")
            originals.append(data)
            return status, data, cpu

        with patch("controller.uuid4", return_value=UUID(int=7)):
            with patch("controller._launch", side_effect=save):
                first = controller.measured_cycle(3)
            self.assertEqual([r["status"] for r in first["rows"]], ["ok"] * 18)
            self.assertEqual(len(originals), 18)
            old_receipts = iter(originals)

            def substitute(*args):
                status, _, cpu = launch(*args)
                self.assertEqual(status, "ok")
                return status, next(old_receipts), cpu

            with patch("controller._launch", side_effect=substitute):
                second = controller.measured_cycle(3)

        self.assertEqual(first["plan_sha256"], second["plan_sha256"])
        self.assertEqual(first["input_sha256"], second["input_sha256"])
        self.assertEqual([r["status"] for r in second["rows"]], ["rejected"] * 18)
        self.assertEqual(len({r["session"] for r in first["rows"] + second["rows"]}), 36)
        self.assertEqual(len(second["summary"]["trials"]), 18)
        for row, trial in zip(second["rows"], second["summary"]["trials"]):
            self.assertIsNone(row["report"])
            self.assertIsNone(trial["replay_success"])
            self.assertEqual(trial["failure_reason"], "rejected")
            self.assertEqual(trial["observation"]["attempts"], 1)

    def test_lost_output_is_rejected_and_measured_cpu_is_retained(self):
        launch = controller._launch

        def drop(*args):
            status, output, cpu = launch(*args)
            self.assertEqual(status, "ok")
            self.assertTrue(output)
            return status, None, cpu

        with patch("controller._launch", side_effect=drop):
            row, observation = self.trial("A")
        self.assertEqual(row["status"], "rejected")
        self.assertIsNone(row["report"])
        self.assertIsNone(row["simulated_tokens"])
        self.assertEqual(observation["attempts"], 1)
        self.assertEqual(observation["metrics"]["cpu_seconds"],
                         row["worker_cpu_seconds"] + row["controller_cpu_seconds"])

    def test_writable_source_with_unchanged_contents_blocks_dispatch(self):
        stage = controller._stage

        def writable(root, files):
            stage(root, files)
            (root / "code/fixture_worker.py").chmod(0o600)

        with patch("controller._stage", side_effect=writable), \
                patch("controller._launch", wraps=controller._launch) as launch:
            row, observation = self.trial("A")
        self.assertEqual(row["status"], "rejected")
        launch.assert_not_called()
        self.assertEqual(observation["attempts"], 0)
        self.assertEqual(row["worker_cpu_seconds"], 0.0)

    def test_equal_two_token_cap_leaves_no_room_for_c_tool_reservation(self):
        with patch("controller._launch", wraps=controller._launch) as launch:
            for arm in "ABC":
                row, observation = self.trial(arm, tokens=2)
                self.assertEqual(observation["limits"]["tokens"], 2)
                if arm == "C":
                    self.assertEqual(row["status"], "budget_exhausted")
                    self.assertEqual(observation["attempts"], 0)
                    self.assertEqual(row["worker_cpu_seconds"], 0.0)
                    self.assertIsNone(row["report"])
                else:
                    self.assertEqual(row["status"], "ok")
                    self.assertEqual(observation["attempts"], 2)
                    self.assertEqual(row["simulated_tokens"], 2)
                    self.assertEqual(row["report"]["value"], 7)
        self.assertEqual(launch.call_count, 2)
