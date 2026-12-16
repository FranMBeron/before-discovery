import json
import unittest
from dataclasses import FrozenInstanceError

from evaluator import aggregate, freeze, score
from ledger import digest
from observer import Observer


RULES = freeze("integer-fixture", 7, 0)
LIMITS = dict(tokens=25, wall_seconds=10, cpu_seconds=5, gpu_seconds=0,
              memory_bytes=100, data_bytes=50)
JOBS = [dict(block=i, arm=arm, workspace=f"{i}-{arm}") for i in range(2) for arm in "ABC"]


def receipt(value=7, control=0):
    data = {"value": value, "control": control}
    return dict(data, evidence_sha256=digest(data))


def observed(status="ok", assisted=False, **changes):
    observer = Observer(LIMITS)
    usage = dict(input_tokens=3, output_tokens=4, cpu_seconds=1, gpu_seconds=0,
                 memory_bytes=40, bytes_read=1, bytes_transferred=0, cost=2)
    observer.record("provider", 1, usage=dict(usage, **changes))
    if assisted:
        observer.record("intervention", 2)
    if status:
        observer.record("finish", 4, status=status)
    return observer.summary()


class EvaluatorTests(unittest.TestCase):
    def test_frozen_blind_success_and_timing(self):
        with self.assertRaises(FrozenInstanceError):
            RULES.expected = 8
        with self.assertRaises(ValueError):
            freeze("fixture", True, 0)
        self.assertNotEqual(RULES.sha256, freeze("integer-fixture", 7, 1).sha256)
        observation = observed()
        row = score(RULES, receipt(), observation, receipt())
        self.assertTrue(row["success"])
        self.assertEqual(row["time_to_valid"], 4)
        self.assertIsNone(row["censored_at"])
        self.assertEqual(row["validated_detections"], 1)
        self.assertEqual(row["false_positives"], 0)
        self.assertEqual(row["error"], 0)
        self.assertNotIn("arm", row)
        self.assertNotIn("workspace", row)
        self.assertNotIn("expected", row)
        observation["metrics"]["tokens"] = 1
        self.assertEqual(row["observation"]["metrics"]["tokens"], 7)
        with self.assertRaises(ValueError):
            score(RULES, receipt(), observation, receipt())
        with self.assertRaises(ValueError):
            score(RULES, receipt(), dict(observed(), arm="B"), receipt())

    def test_reject_assertions_tampering_bad_controls_and_missing_replay(self):
        for report in (None, "success", {}, dict(receipt(), arm="C"), receipt(control=False),
                       dict(receipt(), value=3), dict(receipt(), evidence_sha256="")):
            row = score(RULES, report, observed(), receipt())
            self.assertEqual(row["failure_reason"], "invalid_evidence")
        row = score(RULES, receipt(9), observed(), receipt(9))
        self.assertEqual(row["failure_reason"], "incorrect")
        self.assertEqual(row["error"], 2)
        row = score(RULES, receipt(7, 1), observed(), receipt(7, 1))
        self.assertEqual(row["failure_reason"], "negative_control_failed")
        self.assertEqual(row["false_positives"], 1)
        for replay, outcome in ((receipt(4), False), (None, None), (receipt(control=False), False)):
            row = score(RULES, receipt(), observed(), replay)
            self.assertIs(row["replay_success"], outcome)
            self.assertFalse(row["success"])
            self.assertEqual(row["validated_detections"], 0)

    def test_valid_evidence_does_not_override_failed_or_unverified_trial(self):
        for status in ("timeout", "crash", "abstention", "budget_exhausted",
                       "rejected", "interrupted", "failed", None):
            row = score(RULES, receipt(), observed(status), receipt())
            self.assertFalse(row["success"])
            self.assertIsNone(row["time_to_valid"])
            self.assertEqual(row["failure_reason"], status or "incomplete")
            self.assertEqual(row["censored_at"], 4 if status else 1)
        for reason, changes in (("assisted", dict(assisted=True)),
                                ("unverified_limit", dict(gpu_seconds=None)),
                                ("limit_exceeded", dict(input_tokens=25))):
            row = score(RULES, receipt(), observed(**changes), receipt())
            self.assertEqual(row["failure_reason"], reason)

    def test_direct_report_alias_is_not_an_independent_replay(self):
        report = receipt()
        row = score(RULES, report, observed(), report)
        self.assertFalse(row["success"])
        self.assertFalse(row["replay_success"])
        self.assertEqual(row["failure_reason"], "replay_failed")
        self.assertEqual(row["validated_detections"], 0)

    def test_aggregate_rejects_inconsistent_outcomes_and_edited_observations(self):
        for failed in (score(RULES, receipt(), observed("crash"), receipt()),
                       score(RULES, receipt(), observed(), None),
                       score(RULES, receipt(8), observed(), receipt(8)),
                       score(RULES, receipt(control=1), observed(), receipt(control=1))):
            edited = dict(failed, success=True, failure_reason=None, validated_detections=1,
                          time_to_valid=4, censored_at=None)
            with self.subTest(reason=failed["failure_reason"]), self.assertRaises(ValueError):
                aggregate(JOBS, {"0-A": edited})
        passed = score(RULES, receipt(), observed(), receipt())
        for changes in (dict(error=False), dict(false_positives=False), dict(replay_success=1),
                        dict(validated_detections=0), dict(time_to_valid=0)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                aggregate(JOBS, {"0-A": dict(passed, **changes)})
        passed["observation"]["metrics"]["cost"] = 0
        with self.assertRaises(ValueError):
            aggregate(JOBS, {"0-A": passed})

    def test_paired_denominators_include_every_assignment_and_failed_costs(self):
        passed = score(RULES, receipt(), observed(), receipt())
        failed = score(RULES, None, observed("crash"), None)
        results = {"0-A": failed, "0-B": passed, "1-B": failed, "0-C": passed, "1-C": passed}
        summary = aggregate(JOBS, results)
        json.dumps(summary, allow_nan=False)
        self.assertEqual(len(summary["trials"]), 6)
        self.assertEqual(summary["trials"][3]["failure_reason"], "missing_result")
        self.assertEqual(summary["trials"][3].keys(), summary["trials"][0].keys())
        self.assertEqual(summary["trials"][4]["failure_reason"], "crash")
        a, b, c = (summary["arms"][arm] for arm in "ABC")
        self.assertEqual([a["assigned"], b["assigned"], c["assigned"]], [2, 2, 2])
        self.assertEqual([a["successes"], b["successes"], c["successes"]], [0, 1, 2])
        self.assertIsNone(a["cost_per_assigned"])
        self.assertIsNone(a["cost_per_success"])
        self.assertEqual(b["cost_per_assigned"], 2)
        self.assertEqual(b["cost_per_success"], 4)
        self.assertEqual(c["cost_per_success"], 2)
        primary = summary["contrasts"]["C-B"]
        self.assertEqual(primary["assigned_pairs"], 2)
        self.assertEqual([p["difference"] for p in primary["pairs"]], [0, 1])
        self.assertEqual(primary["mean_difference"], 0.5)
        self.assertAlmostEqual(primary["standard_error"], 0.5)
        self.assertEqual(summary["contrasts"]["C-A"]["mean_difference"], 1)
        self.assertEqual(summary["contrasts"]["B-A"]["mean_difference"], 0.5)
        one = aggregate(JOBS[:3], {j["workspace"]: failed for j in JOBS[:3]})
        self.assertIsNone(one["contrasts"]["C-B"]["standard_error"])
        self.assertIsNone(one["arms"]["A"]["cost_per_success"])

    def test_no_unassigned_replacements_or_rule_drift(self):
        row = score(RULES, receipt(), observed(), receipt())
        changed = score(freeze("integer-fixture", 8, 0), receipt(), observed(), receipt())
        other = Observer(dict(LIMITS, tokens=40))
        other.record("finish", 2, status="crash")
        drift = score(RULES, None, other.summary(), None)
        for jobs, results in ((JOBS + JOBS, {}), (JOBS[:-1], {}), (JOBS, {"extra": row}),
                              (JOBS, {"0-A": row, "0-B": changed}),
                              (JOBS, {"0-A": row, "0-B": drift})):
            with self.assertRaises(ValueError):
                aggregate(jobs, results)
