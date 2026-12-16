import json
import unittest
from unittest.mock import patch

from benchmark import preview
from simulation import simulate


class SimulationTests(unittest.TestCase):
    def test_cycle_has_neutral_limits_private_capabilities_and_deterministic_replay(self):
        with patch("socket.socket", side_effect=AssertionError), \
                patch("subprocess.Popen", side_effect=AssertionError):
            first = simulate(seed=13)
            second = simulate(seed=13)
        self.assertEqual(json.loads(json.dumps(first)), second)
        self.assertEqual(first["mode"], "synthetic-check")
        plan = preview(13)
        self.assertEqual(first["plan_sha256"], second["plan_sha256"])
        trials = first["summary"]["trials"]
        self.assertEqual([t["workspace"] for t in trials],
                         [j["workspace"] for j in plan["assignments"]])
        self.assertEqual(len(trials), 18)
        for row in trials:
            obs = row["observation"]
            kinds = [event["kind"] for event in obs["events"]]
            self.assertEqual(obs["limits"], plan["shared"]["limits"])
            self.assertEqual(obs["metrics"]["tokens"], 2)
            self.assertEqual(kinds.count("provider"), 1)
            self.assertEqual(kinds.count("tool"), int(row["arm"] in "BC"))
            self.assertEqual("planning" in kinds, row["arm"] == "C")
            self.assertTrue(row["replay_success"])
            self.assertTrue(row["success"])

    def test_corrupt_worker_results_are_not_accepted_as_independent_replay(self):
        with patch("fixture_tools.SyntheticTools.execute", return_value={"value": 9, "control": 0}):
            summary = simulate()["summary"]
        for row in summary["trials"]:
            if row["arm"] in "BC":
                self.assertFalse(row["replay_success"])
                self.assertFalse(row["success"])

    def test_tool_failures_preserve_assignment_and_charges(self):
        with patch("fixture_tools.SyntheticTools.execute", side_effect=RuntimeError("synthetic")):
            summary = simulate()["summary"]
        self.assertEqual(len(summary["trials"]), 18)
        for row in summary["trials"]:
            if row["arm"] in "BC":
                self.assertFalse(row["success"])
                self.assertEqual(row["observation"]["metrics"]["tokens"], 2)
                self.assertGreater(row["observation"]["failures"], 0)
                self.assertIsNone(row["time_to_valid"])
