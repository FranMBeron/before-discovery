import json
from pathlib import Path
import tempfile
import unittest

from harness.planning import Policy
from harness.runtime import Runtime
from ledger import digest
from sky_task import SkyDomain, OffsetPlanner
from synthetic_sky import make_scene, sky_tools


class ContractTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tools = sky_tools(make_scene(4, frames=7))
        self.runtime = Runtime(Path(directory.name) / "state", "trial", digest("fixture"),
                               self.tools, 24, Policy(5, 4096, 3), domain=SkyDomain())
        self.planner = OffsetPlanner(self.tools.input_sha256)

    def test_reject_bad_receipts_without_losing_reservation(self):
        call = self.runtime.reserve_next()
        proposal, used = self.planner.propose(call.payload["context"], call.tokens)
        self.runtime.submit(call.action, used, proposal)
        tool = self.runtime.reserve_next()
        result = self.tools.execute(tool.payload["name"], tool.payload["arguments"])
        for change in ({"unit": "Jy"}, {"uncertainty": 0.}, {"flux": True},
                       {"flux": float("inf")}, {"flux": float("nan")}, {"uncertainty": -1.},
                       {"uncertainty": float("inf")}, {"extra": "invalid"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.runtime.reconcile(tool.action, 0, {"result": {**result, **change}})
            self.assertEqual(self.runtime.status, "pending")
        self.runtime.reconcile(tool.action, 0, {"result": result})
        self.assertEqual(self.runtime.result, result)
        evidence = json.loads(self.runtime.context.splitlines()[0])
        self.assertEqual(evidence["artifact_sha256"], digest(result))
        self.assertEqual(json.loads(evidence["summary"])["unit"], "adu")

    def test_untrusted_predictions_and_foreign_citations(self):
        domain = SkyDomain()
        proposal, _ = self.planner.propose("", 3)
        for delta in ({"unit": "other"}, {"min_snr": float("nan")}, {"min_snr": True},
                      {"min_snr": 0.0}, {"min_snr": -1.0}, {"extra": True}):
            with self.assertRaises(ValueError):
                domain.validate_prediction("stack.v1", {**proposal["prediction"], **delta})
        with self.assertRaises(ValueError):
            domain.validate_prediction("project.v1", proposal["prediction"])
        action = self.runtime.reserve_next().action
        self.runtime.submit(action, 2, {"abstain": "no coverage", "refs": [digest("other")]})
        self.assertEqual(self.runtime.status, "rejected")

    def test_abstention_is_charged_and_replayed(self):
        action = self.runtime.reserve_next().action
        abstain = {"abstain": "Insufficient context", "refs": []}
        self.runtime.submit(action, 2, abstain)
        self.assertEqual(self.runtime.status, "abstained")
        self.assertEqual(self.runtime.stop_reason, abstain["abstain"])
        self.assertIsNone(self.runtime.reserve_next())
        self.assertEqual(self.runtime.remaining, 22)
