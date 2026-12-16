from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from benchmark import preview
from evaluator import aggregate, freeze
from ledger import digest
from offline_replay import verify_cycle
from simulation import simulate


class OfflineReplayTests(unittest.TestCase):
    def test_reject_work_outside_assigned_capabilities(self):
        for arm, original, forged in (("A", "provider", "tool"), ("B", "tool", "provider"),
                                      ("C", "planning", "orchestration")):
            changed = deepcopy(self.original)
            trial = next(row for row in changed["summary"]["trials"] if row["arm"] == arm)
            for event in trial["observation"]["events"]:
                if event["kind"] == original:
                    event["kind"] = forged
            with self.subTest(arm=arm), self.assertRaises(ValueError):
                verify_cycle(changed)

    @classmethod
    def setUpClass(cls):
        cls.original = simulate()

    def without_results(self, missing):
        # Remove scores before aggregation, never assignments from the saved plan.
        scores = {
            trial["workspace"]: {key: value for key, value in trial.items()
                                 if key not in {"workspace", "arm", "block"}}
            for trial in self.original["summary"]["trials"]
            if trial["workspace"] not in missing
        }
        summary = aggregate(preview()["assignments"], scores)
        return json.loads(json.dumps(dict(self.original, summary=summary), allow_nan=False))

    def test_missing_results_round_trip_as_assigned_failures(self):
        jobs = preview()["assignments"]
        for missing in ({jobs[0]["workspace"]},
                        {job["workspace"] for job in jobs if job["arm"] == "B"},
                        {job["workspace"] for job in jobs}):
            with self.subTest(missing=len(missing)):
                snapshot = self.without_results(missing)
                summary = snapshot["summary"]
                self.assertEqual(len(summary["trials"]), 18)
                absent = [row for row in summary["trials"]
                          if row["failure_reason"] == "missing_result"]
                self.assertEqual({row["workspace"] for row in absent}, missing)
                for row in absent:
                    self.assertIs(row["success"], False)
                    self.assertIsNone(row["observation"])
                    self.assertIsNone(row["rules_sha256"])
                    self.assertIsNone(row["time_to_valid"])
                    self.assertIsNone(row["censored_at"])
                for arm, stats in summary["arms"].items():
                    lost = sum(row["arm"] == arm for row in absent)
                    self.assertEqual(stats["assigned"], 6)
                    self.assertEqual(stats["successes"], 6 - lost)
                    if lost:
                        self.assertIsNone(stats["total_cost"])
                        self.assertIsNone(stats["cost_per_assigned"])
                        self.assertIsNone(stats["cost_per_success"])
                for contrast in summary["contrasts"].values():
                    self.assertEqual(contrast["assigned_pairs"], 6)
                self.assertIsNone(verify_cycle(snapshot))

    def test_missing_records_must_be_canonical(self):
        trials = self.original["summary"]["trials"]
        for missing in ({trials[0]["workspace"]}, {row["workspace"] for row in trials}):
            saved = self.without_results(missing)
            for change in (
                dict(success=True, failure_reason=None), dict(success=0),
                dict(failure_reason="failed"), dict(rules_sha256=trials[0]["rules_sha256"]),
                dict(task="other"), dict(observation=trials[0]["observation"]),
                dict(validated_detections=0), dict(error=0), dict(false_positives=0),
                dict(time_to_valid=0), dict(censored_at=0), dict(replay_success=False),
                dict(extra=None),
            ):
                changed = deepcopy(saved)
                changed["summary"]["trials"][0].update(change)
                with self.subTest(missing=len(missing), field=list(change)), \
                        self.assertRaises(ValueError):
                    verify_cycle(changed)
            for mutate in (
                lambda summary: summary["trials"][0].pop("error"),
                lambda summary: summary["trials"][1].update(summary["trials"][0]),
                lambda summary: summary["arms"]["B"].update(assigned=5),
                lambda summary: summary["contrasts"]["C-B"].update(assigned_pairs=5),
                lambda summary: summary.update(task="other"),
            ):
                changed = deepcopy(saved)
                mutate(changed["summary"])
                with self.subTest(missing=len(missing), change=mutate), self.assertRaises(ValueError):
                    verify_cycle(changed)

    def test_one_remaining_score_still_requires_frozen_rules_and_limits(self):
        trials = self.original["summary"]["trials"]
        saved = self.without_results({row["workspace"] for row in trials[1:]})
        self.assertIsNone(verify_cycle(saved))
        for mutate in (
            lambda row: row.update(rules_sha256=freeze(row["task"], 7, 1).sha256),
            lambda row: row["observation"]["limits"].update(tokens=20000),
            lambda row: row["observation"]["limits"].pop("cpu_seconds"),
            lambda row: row.update(failure_reason="missing_result"),
        ):
            changed = deepcopy(saved)
            mutate(changed["summary"]["trials"][0])
            with self.subTest(change=mutate), self.assertRaises(ValueError):
                verify_cycle(changed)

    def test_round_trip_and_failures_need_no_execution(self):
        def fail(tools, name, arguments):
            raise RuntimeError

        with patch("fixture_tools.SyntheticTools.execute", fail):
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
