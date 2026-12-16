import json
import unittest
from unittest.mock import patch

from benchmark import preview
from harness.runtime import Runtime
from mock_provider import ScriptedProvider
from simulation import simulate


class SimulationTests(unittest.TestCase):
    def test_c_reconciles_bad_replies_only_when_usage_is_known(self):
        for usage, expected in ((2, "failed"), (None, "pending")):
            states = []

            class TrackedRuntime(Runtime):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, **kwargs)
                    states.append(self)

            with self.subTest(usage=usage), patch("harness.runtime.Runtime", TrackedRuntime), \
                    patch.object(ScriptedProvider, "propose", return_value=(None, usage)):
                trials = simulate()["summary"]["trials"]
                self.assertEqual(len(states), 6)
                self.assertTrue(all(state.status == expected for state in states))
                self.assertTrue(all(not trial["success"] for trial in trials))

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
        def corrupt(tools, name, arguments):
            return {"value": 9, "control": 0}

        with patch("fixture_tools.SyntheticTools.execute", corrupt):
            summary = simulate()["summary"]
        for row in summary["trials"]:
            if row["arm"] in "BC":
                self.assertIs(row["replay_success"], False)
                self.assertFalse(row["success"])

    def test_all_arms_reject_unverified_provider_usage_and_keep_attempt_cost(self):
        propose = ScriptedProvider.propose
        for usage in (None, True, 1, 3, 2.0):
            def bad_receipt(provider, context, limit):
                return propose(provider, context, limit)[0], usage

            with self.subTest(usage=usage), patch.object(ScriptedProvider, "propose", bad_receipt):
                trials = simulate()["summary"]["trials"]
                self.assertEqual(len(trials), 18)
                for row in trials:
                    obs = row["observation"]
                    self.assertFalse(row["success"])
                    self.assertEqual(obs["status"], "rejected")
                    self.assertEqual(obs["missing"], ["tokens"])
                    self.assertIsNone(obs["metrics"]["tokens"])
                    self.assertEqual(obs["attempts"], 1)
                    self.assertEqual(obs["failures"], 1)
                    self.assertEqual(obs["metrics"]["cost"], len(obs["events"]) - 1)

    def test_malformed_responses_and_worker_errors_do_not_drop_assignments(self):
        for provider, changes in ((True, {"return_value": (None, 2)}),
                                  (True, {"return_value": None}),
                                  (True, {"side_effect": TypeError("bad provider")}),
                                  (False, {"return_value": []}),
                                  (False, {"side_effect": IndexError("bad tool")})):
            target = "mock_provider.ScriptedProvider.propose" if provider else "fixture_tools.SyntheticTools.execute"
            def invalid_tool(tools, name, arguments):
                if "side_effect" in changes:
                    raise changes["side_effect"]
                return changes["return_value"]

            fault = patch(target, **changes) if provider else patch(target, invalid_tool)
            with self.subTest(case=changes), fault:
                trials = simulate()["summary"]["trials"]
                self.assertEqual(len(trials), 18)
                for row in trials:
                    self.assertIs(row["success"], not provider and row["arm"] == "A")
                    if not row["success"]:
                        self.assertGreater(row["observation"]["failures"], 0)
                        self.assertIsNone(row["time_to_valid"])

    def test_assertions_escape_the_participant_failure_boundary(self):
        for target in ("mock_provider.ScriptedProvider.propose", "fixture_tools.SyntheticTools.execute"):
            with self.subTest(target=target), patch(target, side_effect=AssertionError):
                with self.assertRaises(AssertionError):
                    simulate()

    def test_tool_failures_preserve_assignment_and_charges(self):
        def fail(tools, name, arguments):
            raise RuntimeError("synthetic")

        with patch("fixture_tools.SyntheticTools.execute", fail):
            summary = simulate()["summary"]
        self.assertEqual(len(summary["trials"]), 18)
        for row in summary["trials"]:
            if row["arm"] in "BC":
                self.assertFalse(row["success"])
                self.assertEqual(row["observation"]["metrics"]["tokens"], 2)
                self.assertGreater(row["observation"]["failures"], 0)
                self.assertIsNone(row["time_to_valid"])
