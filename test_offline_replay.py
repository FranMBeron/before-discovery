from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from evaluator import freeze
from ledger import digest
from offline_replay import verify_cycle
from simulation import simulate


class OfflineReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = simulate()

    def test_round_trip_and_failures_need_no_execution(self):
        with patch("fixture_tools.SyntheticTools.execute", side_effect=RuntimeError):
            failed = simulate(seed=13)
        self.assertTrue(any(not row["success"] for row in failed["summary"]["trials"]))
        with patch("simulation.simulate", side_effect=AssertionError), \
                patch("mock_provider.ScriptedProvider.propose", side_effect=AssertionError), \
                patch("fixture_tools.SyntheticTools.execute", side_effect=AssertionError), \
                patch("harness.runtime.Runtime.__init__", side_effect=AssertionError):
            for seed, original in ((42, self.original), (13, failed)):
                snapshot = json.loads(json.dumps(original))
                self.assertIsNone(verify_cycle(snapshot, seed))
                self.assertEqual(original, snapshot)

    def test_mode_seed_and_complete_assignment_order_are_bound(self):
        with self.assertRaises(ValueError):
            verify_cycle(self.original, seed=13)
        for mutate in (
            lambda copy: copy.update(mode="server"),
            lambda copy: copy.update(plan_sha256=digest("other")),
            lambda copy: copy.update(extra=True),
            lambda copy: copy["summary"]["trials"].reverse(),
            lambda copy: copy["summary"]["trials"].pop(),
            lambda copy: copy["summary"]["trials"].append(copy["summary"]["trials"][0]),
            lambda copy: copy["summary"]["trials"][1].update(copy["summary"]["trials"][0]),
            lambda copy: copy["summary"]["trials"][0].update(block=False),
            lambda copy: copy["summary"]["trials"][0].update(arm="other"),
            lambda copy: copy["summary"]["trials"][0].update(observation=None),
        ):
            changed = deepcopy(self.original)
            mutate(changed)
            with self.subTest(change=mutate), self.assertRaises(ValueError):
                verify_cycle(changed)

    def test_uniform_rule_or_limit_changes_do_not_define_a_new_contract(self):
        for field in ("expected", "control", "limits"):
            changed = deepcopy(self.original)
            for row in changed["summary"]["trials"]:
                if field == "limits":
                    row["observation"]["limits"]["tokens"] += 1
                else:
                    row["rules_sha256"] = freeze(row["task"], 8 if field == "expected" else 7,
                                                 1 if field == "control" else 0).sha256
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify_cycle(changed)

    def test_scores_events_and_paired_statistics_are_rechecked(self):
        for mutate in (
            lambda summary: summary["trials"][0].update(success=False),
            lambda summary: summary["trials"][0]["observation"]["metrics"].update(cost=0),
            lambda summary: summary["trials"][0]["observation"]["events"][0].update(elapsed=99),
            lambda summary: summary["arms"]["C"].update(assigned=5),
            lambda summary: summary["contrasts"]["C-B"]["pairs"][0].update(difference=1),
            lambda summary: summary["contrasts"]["C-A"].update(standard_error=None),
            lambda summary: summary.update(task="other"),
        ):
            changed = deepcopy(self.original)
            mutate(changed["summary"])
            with self.subTest(change=mutate), self.assertRaises(ValueError):
                verify_cycle(changed)
