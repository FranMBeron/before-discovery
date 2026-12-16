"""Offline exercise of the common FITS delivery and independent verifier."""
from copy import deepcopy
from importlib.util import find_spec
import json
import unittest
from unittest.mock import patch

from executor_mission import choose, generate, observe, score


class ProposalTests(unittest.TestCase):
    def test_choice_uses_only_two_selected_observations(self):
        low = dict(dx=-2, flux=-3, uncertainty=1)
        high = dict(dx=2, flux=6, uncertainty=2)
        self.assertEqual(choose([low, high]), 4)
        self.assertEqual(choose([dict(high, dx=-2), dict(low, dx=2)]), -4)
        self.assertEqual(choose([low, dict(high, flux=5)]), 0)
        for rows in ([], [high], [low, low], [low, high, low],
                     [low, dict(high, dx=True)], [low, dict(high, flux=float("nan"))],
                     [low, dict(high, uncertainty=0)], [low, dict(high, uncertainty=True)]):
            with self.assertRaises(ValueError):
                choose(rows)

    def test_closed_decisions_and_seed_bounds(self):
        for action in (dict(op="stack", value=False), dict(op="raw", value=1),
                       dict(op="raw", value=2, code="forbidden"), dict(op="submit", value=2),
                       dict(op="mission_stack.v1", value=2), {"value": 2}):
            with self.assertRaisesRegex(ValueError, "mission action"):
                observe(b"", action)
        for args in ((True, 0), (101, 6), (101, -1), (101, False), (-1, 0)):
            with self.assertRaises(ValueError):
                generate(*args)


def packet(raw, op, override=None):
    rows = [observe(raw, dict(op=op, value=x)) for x in (2, -2)]
    dx = choose(rows) if override is None else override
    rows.append(observe(raw, dict(op=op, value=dx)))
    return json.loads(json.dumps(rows, allow_nan=False)), dict(op="submit", value=dx)


@unittest.skipUnless(find_spec("astropy"), "optional Astropy unavailable")
class BlindMissionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw, cls.key = generate(101, 0)
        cls.rows, cls.answer = packet(cls.raw, "stack")

    def test_reproducible_raw_delivery_without_hidden_key(self):
        self.assertEqual((self.raw, self.key), generate(101, 0))
        line, body = self.raw.split(b"\n", 1)
        self.assertEqual(set(json.loads(line)), {"query", "table", "coverage", "frames"})
        self.assertEqual(body.count(b"SIMPLE  ="), 6)
        self.assertNotIn(b"injected", self.raw)
        self.assertNotIn(b"seed", self.raw)
        for bad in (b"", self.raw[:-1], self.raw + b"x", self.raw[:-1] + b"x"):
            with self.assertRaises(ValueError):
                observe(bad, dict(op="raw", value=2))
        with self.assertRaises(ValueError):
            score(self.raw, generate(101, 1)[1], self.rows, self.answer)

    def test_opposite_evidence_empty_controls_and_route_parity(self):
        for seed in (101, 202):
            decisions = []
            for block in range(6):
                with self.subTest(seed=seed, block=block):
                    raw, key = generate(seed, block)
                    with patch("mission_tools.mission_tools", side_effect=AssertionError), \
                            patch("executor_mission.freeze_inputs", side_effect=AssertionError), \
                            patch("mission_check.evaluate", side_effect=AssertionError):
                        a, answer = packet(raw, "raw")
                    with patch("executor_mission._array_program", side_effect=AssertionError):
                        b, other = packet(raw, "stack")
                    self.assertEqual(answer, other)
                    decisions.append(answer["value"])
                    for left, right in zip(a, b):
                        self.assertAlmostEqual(left["flux"], right["flux"])
                        self.assertAlmostEqual(left["uncertainty"], right["uncertainty"])
                    first = score(raw, key, a, answer)
                    self.assertEqual(first, score(raw, key, b, other))
                    self.assertTrue(first["passed"], first["failures"])
                    self.assertTrue(first["replay_success"])
                    self.assertEqual(first["classification"], "TP" if key["dx"] else "TN")
                    self.assertEqual(first["false_positives"], 0)
                    self.assertEqual(first["usable_offsets"], 84)
                    self.assertEqual(first["injections"], 20)
                    self.assertEqual(set(first["wrong_time"]), {"minus4", "plus4", "reverse"})
            self.assertCountEqual(decisions, [-4, -4, 0, 0, 4, 4])

    def test_independent_scoring_and_missing_replay(self):
        args = self.raw, self.key, self.rows, self.answer
        with patch("executor_mission.observe", side_effect=AssertionError), \
                patch("executor_mission._array_program", side_effect=AssertionError), \
                patch("mission_tools.mission_tools", side_effect=AssertionError), \
                patch("mission_fixture.fake_delivery", side_effect=AssertionError), \
                patch("executor_mission.choose", side_effect=AssertionError):
            self.assertTrue(score(*args)["passed"])
        for missing in (None, [], self.rows[:-1], self.rows[:2]+[dict(self.rows[2], packet=None)]):
            report = score(self.raw, self.key, missing, self.answer)
            self.assertFalse(report["passed"])
            self.assertIsNone(report["classification"])
            self.assertIsNone(report["replay_success"])
            self.assertIsNone(report["false_positives"])

    def test_misleading_claim_is_retained_even_when_pixels_replay(self):
        for block, dx, category in ((0, 0, "FN"), (2, -4, "FP"), (0, -4, "FP")):
            raw, key = generate(101, block)
            rows, answer = packet(raw, "raw", dx)
            report = score(raw, key, rows, answer)
            self.assertFalse(report["passed"])
            self.assertIn("displacement", report["failures"])
            self.assertTrue(report["replay_success"])
            self.assertEqual(report["classification"], category)
            self.assertEqual(report["validated_detections"], 0)
            if category == "FP":
                self.assertGreaterEqual(report["false_positives"], 1)

    def test_edited_summaries_controls_and_arm_leak_fail(self):
        for modify in (lambda rows: rows[0].update(arm="B"),
                       lambda rows: rows[0].update(input_sha256="0"*64),
                       lambda rows: rows[1].update(flux=9.0),
                       lambda rows: rows[0].update(packet={}),
                       lambda rows: rows[2].update(uncertainty=False),
                       lambda rows: rows[2]["packet"]["halves"].reverse(),
                       lambda rows: rows[2]["packet"]["wrong_time"].pop("reverse"),
                       lambda rows: rows[2]["packet"]["nominal"].update(centroid=[0., 0.])):
            rows = deepcopy(self.rows)
            modify(rows)
            report = score(self.raw, self.key, rows, self.answer)
            self.assertFalse(report["passed"])
            self.assertIs(report["replay_success"], False)
            self.assertIsNone(report["classification"])
