"""Independent hidden synthetic controls, injection recovery and replay."""
from copy import deepcopy
from dataclasses import replace
from importlib.util import find_spec
import json
import math
import unittest
from unittest.mock import patch

from ledger import digest
from test_mission_tools import measure


def submission(tools):
    return dict(nominal=measure(tools),
                halves=[measure(tools, half=k) for k in (1, 2)],
                wrong_time={"reverse": measure(tools, reverse=1),
                            "minus4": measure(tools, day_shift=-4),
                            "plus4": measure(tools, day_shift=4)})


@unittest.skipUnless(find_spec("astropy"), "optional Astropy unavailable")
class MissionCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from mission_fixture import invented_inputs
        from mission_tools import mission_tools
        cls.signal = invented_inputs(101)
        cls.empty = invented_inputs(202, injected=False)
        cls.tools = mission_tools(cls.signal, cls.signal.sha256)
        cls.packet = submission(cls.tools)
        cls.blank = submission(mission_tools(cls.empty, cls.empty.sha256))

    def evaluate(self, x, packet, truth):
        from mission_check import evaluate
        with patch("tool_registry.ToolRegistry.execute", side_effect=AssertionError), \
                patch("mission_tools._positions", side_effect=AssertionError), \
                patch("mission_fixture.fake_delivery", side_effect=AssertionError):
            result = evaluate(x, x.sha256, packet, injected=truth)
        json.dumps(result, allow_nan=False)
        return result

    def test_positive_empty_controls_and_independent_prebackground_injection(self):
        for x, packet, truth in ((self.signal, self.packet, True), (self.empty, self.blank, False)):
            with self.subTest(truth=truth):
                before = x.sha256
                result = self.evaluate(x, packet, truth)
                self.assertTrue(result["replay_success"])
                self.assertTrue(result["passed"], result["failures"])
                self.assertEqual(result["classification"], "TP" if truth else "TN")
                self.assertEqual(result["validated_detections"], int(truth))
                self.assertEqual(result["false_positives"], 0)
                self.assertEqual(set(result["wrong_time"]), {"reverse", "minus4", "plus4"})
                self.assertTrue(all(abs(v["score"]) < 3 for v in result["wrong_time"].values()))
                self.assertEqual(len(result["halves"]), 2)
                if truth:
                    self.assertTrue(all(half["flux"] > 0 for half in result["halves"]))
                    self.assertLess(result["centroid_error"], result["centroid_limit"])
                self.assertEqual(len(result["injections"]), 20)
                self.assertEqual(len({tuple(r["offset"]) for r in result["injections"]}), 20)
                for row in result["injections"]:
                    # The injected halo must perturb the fitted background.
                    self.assertGreater(row["background_delta"], 0)
                    self.assertTrue(0.8 <= row["recovery"] <= 1.2)
                self.assertEqual(x.sha256, before)

    def test_84_unique_offsets_agree_with_separately_executed_tools(self):
        result = self.evaluate(self.signal, self.packet, True)
        offsets = result["offsets"]
        self.assertEqual(len(offsets), 84)
        self.assertEqual(len({tuple(r["offset"]) for r in offsets}), 84)
        self.assertEqual(result["usable_offsets"], 84)
        for row in offsets:
            dx, dy = row["offset"]
            self.assertTrue(8 <= math.hypot(dx, dy) <= 48)
            comparison = measure(self.tools, dx=dx, dy=dy)
            self.assertAlmostEqual(row["flux"], comparison["flux"], places=7)
            self.assertEqual(row["exclusions"], {"fake-1": "quality"})

    def test_truth_is_independent_of_pixels_and_replay(self):
        for x, packet, truth in ((self.empty, self.blank, True), (self.signal, self.packet, False)):
            row = self.evaluate(x, packet, truth)
            self.assertFalse(row["passed"])
            self.assertTrue(row["replay_success"])
            self.assertEqual(row["classification"], "FN" if truth else "FP")
            self.assertEqual(row["false_positives"], int(not truth))
            self.assertEqual(row["validated_detections"], 0)
            self.assertNotIn("injected", x.manifest)

    def test_offset_and_wrong_time_signals_fail_despite_matching_replay(self):
        from mission_fixture import invented_inputs
        from mission_tools import mission_tools
        for dx, gate in ((1, "centroid"), (-16, "wrong_time"), (16, "wrong_time")):
            x = invented_inputs(101, offset=(dx, 0))
            row = self.evaluate(x, submission(mission_tools(x, x.sha256)), dx == 1)
            self.assertTrue(row["replay_success"])
            self.assertEqual(row["failures"], [gate])
            self.assertEqual(row["validated_detections"], 0)
            if gate == "wrong_time":
                self.assertEqual(row["control_false_positives"], 1)
                self.assertGreater(row["wrong_time"]["plus4" if dx > 0 else "minus4"]["score"], 3)

    def test_single_half_and_partial_control_coverage_stay_visible(self):
        from mission_tools import mission_tools
        x = self.signal
        frames = tuple(e if i < 4 else replace(e, quality=1) for i, e in enumerate(x.exposures))
        single = replace(x, exposures=frames)
        row = self.evaluate(single, submission(mission_tools(single, single.sha256)), True)
        self.assertIn("halves", row["failures"])
        self.assertEqual(row["halves"][1]["used"], 0)
        # Put the first control at a detector edge in some exposures.
        frames = tuple(replace(e, crpix=(120., 71.)) if i < 2 else e
                       for i, e in enumerate(x.exposures))
        partial = replace(x, exposures=frames)
        row = self.evaluate(partial, submission(mission_tools(partial, partial.sha256)), True)
        edge = next(r for r in row["offsets"] if r["offset"] == [48, 0])
        self.assertIn("edge", edge["exclusions"].values())
        self.assertTrue(edge["complete"])

    def test_missing_replay_and_forged_evidence_cannot_pass(self):
        from mission_check import evaluate
        with self.assertRaises(ValueError):
            evaluate(self.signal, digest("different"), self.packet, injected=True)
        absent = self.evaluate(self.signal, None, True)
        self.assertIsNone(absent["replay_success"])
        self.assertFalse(absent["passed"])
        self.assertIsNone(absent["classification"])
        self.assertEqual(absent["reference_classification"], "TP")
        self.assertIsNone(absent["false_positives"])
        for mutate in (lambda p: p.update(arm="B"), lambda p: p["halves"].reverse(),
                       lambda p: p["nominal"].update(centroid=[0., 0.]),
                       lambda p: p["wrong_time"].pop("plus4"),
                       lambda p: p["nominal"]["frames"][1].update(excluded="edge"),
                       lambda p: p["nominal"]["frames"][0].update(weight=False),
                       lambda p: p["nominal"]["stack"][1].__setitem__(1, float("nan"))):
            edited = deepcopy(self.packet)
            mutate(edited)
            row = self.evaluate(self.signal, edited, True)
            self.assertFalse(row["passed"])
            self.assertIs(row["replay_success"], False)
            self.assertIsNone(row["classification"])
            self.assertEqual(row["validated_detections"], 0)

    def test_exclusions_retained_when_no_controls_are_usable(self):
        from mission_tools import mission_tools
        x = replace(self.signal, exposures=tuple(replace(e, quality=1) for e in self.signal.exposures))
        packet = submission(mission_tools(x, x.sha256))
        row = self.evaluate(x, packet, False)
        self.assertFalse(row["passed"])
        self.assertIsNone(row["classification"])
        self.assertEqual(row["usable_offsets"], 0)
        self.assertEqual(len(row["offsets"]), 84)
        self.assertTrue(all(len(r["exclusions"]) == 8 for r in row["offsets"]))
        self.assertTrue(all(r["recovery"] is None for r in row["injections"]))
        self.assertIn("offset_coverage", row["failures"])
