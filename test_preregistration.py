"""Synthetic, assignment-level checks of the frozen paired analysis."""
from copy import deepcopy
from itertools import permutations
import json
from math import log, sqrt
from random import getstate
import unittest

from ledger import digest
from preregistration import freeze, report, simulate_power


CAPS = dict(tokens=10, wall_seconds=30, cpu_seconds=10, gpu_seconds=0,
            memory_bytes=100, data_bytes=500, cost=3)


def example(cycles=1):
    jobs, rows = [], []
    for block, order in enumerate(list(permutations("ABC")) * cycles):
        for arm in order:
            session = digest(["invented", block, arm])
            jobs.append(dict(index=len(jobs), block=block, session=session,
                             arm=arm, input_sha256=digest(["input", block])))
            rows.append(dict(block=block, session=session, arm=arm,
                             verdict=dict(passed=True, replay_success=True),
                             success=True, pending=False, reason=None,
                             time_to_valid=2, censored_at=None, interventions=0,
                             observed=dict(CAPS, cost=1.5, wall_seconds=3)))
    return jobs, rows


def failed(row, reason):
    row.update(success=False, reason=reason, time_to_valid=None, censored_at=3, verdict=None)


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.jobs, self.rows = example()
        self.plan = freeze(self.jobs, CAPS)
        self.c = [r for r in self.rows if r["arm"] == "C"]

    def test_paired_effects_after_blind_join_and_replay(self):
        for row in self.rows:
            if row["block"] not in {"A": (), "B": (0, 1), "C": (1, 2, 4)}[row["arm"]]:
                failed(row, "abstain")
        result = report(self.plan, list(reversed(self.rows)))
        self.assertEqual(result, report(json.loads(json.dumps(self.plan)), self.rows))
        self.assertEqual(result["plan_sha256"], digest(self.plan))
        self.assertTrue(result["pilot_only"])
        contrasts = result["contrasts"]
        primary = contrasts["C-B"]
        self.assertEqual(primary["role"], "primary")
        self.assertEqual(primary["differences"], [-1, 0, 1, 0, 1, 0])
        self.assertEqual((primary["left_only"], primary["right_only"], primary["ties"]), (2, 1, 3))
        self.assertEqual(primary["mean"], 1 / 6)
        self.assertEqual(primary["interval"], [1 / 6 - sqrt(2 * log(40) / 6), 1])
        self.assertFalse(primary["threshold_met"])
        self.assertEqual(contrasts["B-A"]["mean"], 2 / 6)
        self.assertEqual(contrasts["C-A"]["mean"], 3 / 6)
        for key in ("B-A", "C-A"):
            self.assertEqual(contrasts[key]["role"], "secondary")
            self.assertIsNone(contrasts[key]["threshold_met"])
        self.assertEqual(result["arms"]["C"]["cost_per_success"], 3)
        self.assertEqual(result["arms"]["C"]["cost_per_assigned"], 1.5)
        self.assertEqual(result["arms"]["A"]["total_cost"], 9)
        self.assertIsNone(result["arms"]["A"]["cost_per_success"])

    def test_repeated_inputs_are_not_independent_replications(self):
        jobs, rows = example(2)
        for row in rows:
            if row["arm"] == "B":
                failed(row, "timeout")
        distinct = report(freeze(jobs, CAPS), rows)
        self.assertTrue(distinct["contrasts"]["C-B"]["threshold_met"])
        self.assertTrue(distinct["pilot_only"])
        for job in jobs:
            job["input_sha256"] = digest(job["block"] % 6)
        repeated = report(freeze(jobs, CAPS), rows)
        self.assertEqual(repeated["distinct_inputs"], 6)
        self.assertFalse(repeated["contrasts"]["C-B"]["threshold_met"])
        self.assertEqual(repeated["contrasts"]["C-B"]["assigned_pairs"], 12)

    def test_missing_replay_rows_clocks_pending_and_omissions(self):
        self.rows.remove(self.c[0])
        failed(self.c[1], "missing_replay")
        failed(self.c[2], "pending")
        self.c[2]["pending"] = True
        failed(self.c[3], "timeout")
        self.c[4]["observed"]["wall_seconds"] = None
        result = report(self.plan, self.rows)
        arm = result["arms"]["C"]
        self.assertEqual(arm["failures"], {"missing_row": 1, "missing_replay": 1, "pending": 1,
                                           "timeout": 1, "missing_metric": 1})
        self.assertEqual(arm["assigned"], 6)
        self.assertEqual(arm["successes"], 1)
        self.assertEqual(arm["censored"], 5)
        self.assertEqual(arm["unknown_censor_times"], 2)
        self.assertEqual(arm["unknown_costs"], 2)
        self.assertEqual(arm["observed_cost"], 7.5)
        self.assertEqual(arm["missing_metrics"]["wall_seconds"], 2)
        self.assertIsNone(arm["total_cost"])
        self.assertIsNone(arm["cost_per_assigned"])
        self.assertIsNone(arm["cost_per_success"])
        self.assertEqual(result["contrasts"]["C-B"]["missing_pairs"], 4)
        self.assertEqual(result["contrasts"]["C-B"]["mean"], -5 / 6)
        trials = [r for r in result["trials"] if r["arm"] == "C"]
        self.assertEqual([r["censored_at"] for r in trials], [None, 3, 3, 3, None, None])
        self.assertEqual([r["time_to_valid"] for r in trials], [None] * 5 + [2])

    def test_unresolved_cost_never_becomes_zero_or_complete(self):
        self.c[0]["pending"] = True
        arm = report(self.plan, self.rows)["arms"]["C"]
        self.assertEqual(arm["observed_cost"], 9)
        self.assertIsNone(arm["total_cost"])
        empty = report(self.plan, [])
        for arm in empty["arms"].values():
            self.assertEqual(arm["assigned"], 6)
            self.assertEqual(arm["successes"], 0)
            self.assertIsNone(arm["observed_cost"])
            self.assertIsNone(arm["total_cost"])

    def test_decimal_receipts_and_incomplete_totals(self):
        for row in self.c:
            row["observed"]["cost"] = .1
        arm = report(self.plan, self.rows)["arms"]["C"]
        self.assertEqual(arm["total_cost"], .6)
        self.assertEqual(arm["cost_per_success"], .1)
        self.c[0]["observed"]["cost"] = None
        arm = report(self.plan, self.rows)["arms"]["C"]
        self.assertEqual(arm["successes"], 5)
        self.assertEqual(arm["observed_cost"], .5)
        self.assertIsNone(arm["total_cost"])
        self.assertIsNone(arm["cost_per_success"])

    def test_no_credit_for_assistance_bad_evidence_or_unknown_usage(self):
        self.c[0]["interventions"] = 1
        self.c[1]["verdict"]["replay_success"] = None
        self.c[2]["verdict"]["passed"] = 1
        self.c[3]["verdict"] = None
        self.c[4]["time_to_valid"] = None
        del self.c[5]["observed"]["tokens"]
        arm = report(self.plan, self.rows)["arms"]["C"]
        self.assertEqual(arm["successes"], 0)
        self.assertEqual(arm["failures"], dict(assisted=1, unverified_replay=1, failed_checks=1,
                                               missing_result=1, missing_event_time=1, missing_metric=1))

    def test_requires_explicit_evidence_of_no_assistance(self):
        del self.c[0]["interventions"]
        self.c[1]["interventions"] = None
        result = report(self.plan, self.rows)
        arm = result["arms"]["C"]
        self.assertEqual(arm["successes"], 4)
        self.assertEqual(arm["unknown_interventions"], 2)
        self.assertEqual(arm["failures"], {"unknown_interventions": 2})

    def test_conflicting_pending_flag_cannot_publish_complete_cost(self):
        failed(self.c[0], "pending")
        with self.assertRaises(ValueError):
            report(self.plan, self.rows)
        self.c[0].update(reason="timeout", pending=True)
        with self.assertRaises(ValueError):
            report(self.plan, self.rows)

    def test_reject_placeholder_input_and_non_json_design(self):
        for job in self.jobs[:3]:
            job["input_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            freeze(self.jobs, CAPS)
        self.plan["power_design"] = tuple(self.plan["power_design"])
        with self.assertRaises(ValueError):
            report(self.plan, self.rows)

    def test_each_ceiling_inclusive_and_enforced(self):
        for i, metric in enumerate(CAPS):
            self.rows[i]["observed"][metric] = CAPS[metric] + 1
        for i in range(7, 14):
            self.rows[i]["observed"] = CAPS.copy()
        trials = report(self.plan, self.rows)["trials"]
        self.assertEqual([t["exceeded"] for t in trials[:7]], [[k] for k in CAPS])
        self.assertEqual(sum(t["success"] for t in trials), 11)

    def test_invalid_trial_or_measurement_cannot_enter_report(self):
        for key, value in (("pending", 1), ("time_to_valid", 4), ("interventions", False),
                           ("censored_at", 3), ("index", 11), ("index", False),
                           ("observed", {"tokens": True}), ("observed", {"cost": float("nan")}),
                           ("observed", {"wall_seconds": -1}), ("observed", {"new": 1}),
                           ("success", 1), ("block", False), ("arm", "B"),
                           ("input_sha256", digest("other")), ("session", "unknown"),
                           ("limits", dict(CAPS, tokens=11)), ("rerun", True)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                report(self.plan, [dict(self.rows[0], **{key: value})])
        with self.assertRaises(ValueError):
            report(self.plan, self.rows + self.rows[:1])

    def test_no_incomplete_drifted_or_unbalanced_plans(self):
        for change in (dict(index=False), dict(block=True), dict(session=self.jobs[1]["session"]),
                       dict(arm="B"), dict(input_sha256=digest("other")), dict(rerun=True),
                       dict(limits=dict(CAPS, tokens=9))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                freeze([dict(self.jobs[0], **change)] + self.jobs[1:], CAPS)
        with self.assertRaises(ValueError):
            freeze(self.jobs[3:], CAPS)
        for caps in ({}, dict(CAPS, tokens=True), dict(CAPS, memory_bytes=0)):
            with self.assertRaises(ValueError):
                freeze(self.jobs, caps)
        changed = deepcopy(self.plan)
        changed["contrasts"]["C-B"] = "secondary"
        with self.assertRaises(ValueError):
            report(changed, self.rows)
        self.jobs[0]["index"] = 29
        self.assertEqual(self.plan["assignments"][0]["index"], 0)


class SimulationTests(unittest.TestCase):
    def test_known_extremes_and_pilot_bound(self):
        for n, win, loss, expected in ((6, 1, 0, 0), (12, 1, 0, 1), (120, 0, 1, 0), (120, 0, 0, 0)):
            result = simulate_power(seed=3, blocks=n, draws=20, win=win, loss=loss)
            self.assertEqual(result["power"], expected)
            self.assertLessEqual(result["mc_interval"][0], expected)
            self.assertGreaterEqual(result["mc_interval"][1], expected)

    def test_seeded_scenarios_ignore_observed_outcomes_and_global_rng(self):
        state = getstate()
        jobs, rows = example()
        plan = freeze(jobs, CAPS)
        power = report(plan, rows)["power"]
        self.assertEqual(power, report(plan, [])["power"])
        self.assertEqual([p["hits"] for p in power], [0, 896, 0])
        self.assertEqual(getstate(), state)

    def test_bad_probabilities_and_unbounded_designs(self):
        valid = dict(blocks=6, seed=0, win=.1, loss=.2, draws=10)
        for change in (dict(win=True), dict(win=.81), dict(loss=float("nan")), dict(draws=-1),
                       dict(seed=1.2), dict(blocks=10**9), dict(blocks=False)):
            with self.assertRaises(ValueError):
                simulate_power(**dict(valid, **change))


if __name__ == "__main__":
    unittest.main()
