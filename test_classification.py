"""Synthetic blinded submission and accounting regressions."""
from copy import deepcopy
from itertools import product
import unittest

from benchmark import preview
import evaluator
from test_evaluator import observed, receipt


class ClassificationTests(unittest.TestCase):
    def test_empty_nominal_flags_are_distinct_from_controls(self):
        rules = evaluator.freeze("sky-pair.v1", 0, 0)
        row = evaluator.score(rules, receipt(0), observed(), receipt(0))
        self.assertTrue(row["success"])
        self.assertEqual(row["validated_detections"], 0)

    def test_false_alarm_even_with_clean_control(self):
        rules = evaluator.freeze("sky-pair.v1", 0, 0)
        row = evaluator.score(rules, receipt(1), observed(), receipt(1))
        self.assertEqual(row["false_positives"], 1)

    def test_crossed_binary_controls_and_replay(self):
        for truth, claim, control, replayed in product((0, 1), (0, 1), (0, 1), (True, None, False)):
            with self.subTest(truth=truth, claim=claim, control=control, replay=replayed):
                rules = evaluator.freeze_binary("binary-fixture", truth)
                independent = (None if replayed is None else
                               receipt(claim if replayed else 1 - claim, control))
                row = evaluator.score(rules, receipt(claim, control), observed(), independent)
                self.assertEqual(row["classification"], ("T" if claim == truth else "F")
                                 + ("P" if claim else "N"))
                self.assertIs(row["replay_success"], replayed)
                self.assertEqual(row["control_false_positives"], control)
                self.assertEqual(row["nominal_false_positives"], int(claim > truth))
                self.assertEqual(row["false_positives"], int(claim > truth) + control)
                valid = truth == claim and not control and replayed is True
                self.assertIs(row["success"], valid)
                self.assertEqual(row["validated_detections"], int(valid and truth))
                self.assertEqual(row["censored_at"], None if valid else 4)

    def test_only_exact_binary_and_separate_replay_accepted(self):
        rules = evaluator.freeze_binary("test", 1)
        for invalid in (True, 0.0, -1, 2, None):
            with self.assertRaises(ValueError):
                evaluator.freeze_binary("test", invalid)
            for bad in (receipt(invalid), receipt(1, invalid)):
                row = evaluator.score(rules, bad, observed(), deepcopy(bad))
                self.assertEqual(row["failure_reason"], "invalid_evidence")
                self.assertIsNone(row["classification"])
        report = receipt(1)
        self.assertFalse(evaluator.score(rules, report, observed(), report)["success"])

    def test_consistent_relabelling_of_empty_scene_cannot_inflate_detection_count(self):
        rules = evaluator.freeze_binary("test", 0)
        row = evaluator.score(rules, receipt(0), observed(), receipt(0))
        row["classification"] = row["submissions"][0]["classification"] = "TP"
        row["validated_detections"] = 1
        with self.assertRaisesRegex(ValueError, "binary rule"):
            evaluator.aggregate(preview()["assignments"], {"preview-42-0-C": row})

    def test_score_by_receipt_time_not_verification_order(self):
        rules = evaluator.freeze_binary("test", 1)
        candidates = [dict(elapsed=3, report=receipt(1), replay=receipt(1)),
                      dict(elapsed=1, report=receipt(1), replay=None),
                      dict(elapsed=1.5, report=receipt(1), replay=receipt(0)),
                      dict(elapsed=2, report=receipt(1), replay=receipt(1))]
        row = evaluator.score_submissions(rules, candidates, observed())
        self.assertEqual(row["time_to_valid"], 2)
        self.assertEqual([s["elapsed"] for s in row["submissions"]], [1, 1.5, 2, 3])
        self.assertNotIn("arm", row)
        self.assertNotIn("workspace", row)
        for patch in (dict(arm="A"), dict(workspace="B"), dict(elapsed=True),
                      dict(elapsed=-1), dict(elapsed=4.1), dict(elapsed=float("nan"))):
            with self.assertRaises(ValueError):
                evaluator.score_submissions(rules, [dict(candidates[0], **patch)], observed())
        for observation, choices in ((observed(), []), (observed(), candidates[1:3]),
                                     (observed("crash"), candidates),
                                     (observed(cpu_seconds=None), candidates)):
            failed = evaluator.score_submissions(rules, choices, observation)
            self.assertFalse(failed["success"])
            self.assertEqual(failed["censored_at"], 4)
            self.assertIsNone(failed["time_to_valid"])
        row["time_to_valid"] = 3
        with self.assertRaises(ValueError):
            evaluator.aggregate(preview()["assignments"], {"preview-42-0-C": row})

    def test_missingness_discordance_and_costs_keep_six_pairs(self):
        rules = evaluator.freeze_binary("test", 1)
        jobs = preview()["assignments"]
        passed = evaluator.score(rules, receipt(1), observed(), receipt(1))
        failed = evaluator.score(rules, receipt(1), observed("timeout"), None)
        unknown = evaluator.score(rules, receipt(1), observed(cost=None), None)
        scores = {"preview-42-0-C": passed, "preview-42-1-C": failed,
                  "preview-42-1-B": passed, "preview-42-0-B": unknown}
        summary = evaluator.aggregate(jobs, scores)
        self.assertEqual(len(summary["trials"]), 18)
        self.assertEqual(summary["arms"]["C"]["missing_results"], 4)
        self.assertEqual(summary["arms"]["B"]["missing_costs"], 5)
        self.assertEqual(summary["arms"]["C"]["observed_cost"], 4)
        self.assertIsNone(summary["arms"]["C"]["cost_per_success"])
        self.assertEqual(summary["arms"]["A"]["missing_results"], 6)
        self.assertEqual(summary["arms"]["B"]["missing_replays"], 5)
        for label, contrast in summary["contrasts"].items():
            self.assertEqual(contrast["role"], "primary" if label == "C-B" else "secondary")
            self.assertEqual(contrast["assigned_pairs"], 6)
        primary = summary["contrasts"]["C-B"]
        self.assertEqual(primary["discordant_pairs"], 2)
        self.assertEqual((primary["left_only"], primary["right_only"]), (1, 1))
        self.assertEqual(primary["missing_pairs"], 4)

    def test_later_valid_negative_does_not_erase_earlier_false_alarms(self):
        rules = evaluator.freeze_binary("empty", 0)
        reports = [dict(elapsed=1, report=receipt(1), replay=receipt(1)),
                   dict(elapsed=2, report=receipt(0, 1), replay=receipt(0, 1)),
                   dict(elapsed=3, report=receipt(0), replay=receipt(0))]
        score = evaluator.score_submissions(rules, reports, observed())
        self.assertTrue(score["success"])
        self.assertEqual(score["time_to_valid"], 3)
        self.assertEqual(score["classification"], "TN")
        jobs = preview()["assignments"]
        stats = evaluator.aggregate(jobs, {jobs[0]["workspace"]: score})["arms"][jobs[0]["arm"]]
        self.assertEqual(stats["classifications"]["TN"], 1)
        self.assertEqual(stats["submissions"], 3)
        self.assertEqual(stats["nominal_false_positives"], 1)
        self.assertEqual(stats["control_false_positives"], 1)
        self.assertEqual(stats["missing_results"], 5)
