"""Interrupt a C run across the controller and participant durability boundary."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from dispatch_ledger import DispatchLedger
from fixture_tools import SyntheticTools
from harness.planning import Policy
from harness.runtime import Runtime
from ledger import digest
from mock_provider import ScriptedProvider


class DurableIntegrationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.state = self.root / "participant" / "state.json"
        self.head = self.state.with_suffix(".json.ledger")
        self.trial = "opaque-session"
        self.protocol = digest("invented")
        self.tools = SyntheticTools({"samples": [2, 6], "controls": [-1, 1]})
        self.limits = dict(tokens=4, wall_seconds=4, cpu_seconds=2, gpu_seconds=0,
                           data_bytes=20, memory_bytes=50, cost=4)
        self.provider = ScriptedProvider([dict(name="pair_sum.v1", refs=[], max_tokens=1,
                                               prediction=8, stop="match",
                                               arguments=dict(input_sha256=self.tools.input_sha256,
                                                              index=0))])

    def participant(self, resume=True):
        return Runtime(self.state, self.trial, self.protocol, self.tools, self.limits["tokens"],
                       Policy(1, 512, 2), resume=resume)

    def controller(self, resume=True):
        return DispatchLedger(self.root / "controller" / "book", self.trial, self.protocol,
                              self.limits, resume=resume)

    def restore(self, snapshot):
        self.state.write_bytes(snapshot[0])
        self.head.write_bytes(snapshot[1])
        return self.participant()

    def test_compromised_participant_cannot_repeat_or_edit_a_completed_dispatch(self):
        self.controller(False)
        self.participant(False)
        snapshots = []
        with patch.object(self.tools, "execute", wraps=self.tools.execute) as execute:
            for kind in ("provider", "tool"):
                # Drop each object after one persistent operation.
                self.assertTrue(self.participant().prepare_next())
                snapshots.append((self.state.read_bytes(), self.head.read_bytes()))
                request = self.participant().claim_prepared()
                action = request.action.key
                tokens = int(kind == "provider")
                usage = dict(input_tokens=tokens, output_tokens=tokens, cpu_seconds=1,
                             gpu_seconds=0, bytes_read=6, bytes_transferred=4,
                             memory_bytes=50, cost=2)
                self.assertTrue(self.controller().reserve(action, kind, request.payload, usage, 2))
                self.assertTrue(self.controller().claim(action))
                self.assertFalse(self.controller().claim(action))
                self.assertEqual(self.participant().status, "pending")
                if kind == "provider":
                    result, used = self.provider.propose(request.payload["context"], request.tokens)
                    self.assertEqual(used, 2 * tokens)
                    method = "submit"
                else:
                    result = {"result": self.tools.execute(request.payload["name"],
                                                           request.payload["arguments"])}
                    method = "reconcile"
                self.assertFalse(self.controller().claim(action))
                self.controller().record(action, result, usage, 2)
                receipt = self.controller().pending["receipt"]
                changed = dict(receipt, result={"false": True})
                del changed["sha256"]
                with self.assertRaises(ValueError):
                    self.controller().settle(dict(changed, sha256=digest(changed)))
                self.assertTrue(self.controller().settle(receipt))
                for _ in range(2):
                    self.assertFalse(self.controller().settle(receipt))
                args = (request.action, 2 * tokens, receipt["result"])
                self.assertTrue(getattr(self.participant(), method)(*args))
                for _ in range(2):
                    self.assertFalse(getattr(self.participant(), method)(*args))
            self.assertEqual(self.participant().status, "complete")
            self.assertEqual(self.participant().result, {"value": 8, "control": 0})
            final = self.state.read_bytes(), self.head.read_bytes()
            # Even a coordinated rewrite of the entire participant directory
            # cannot roll back the ledger in controller custody.
            for snapshot in snapshots:
                forged = self.restore(snapshot).claim_prepared()
                self.assertFalse(self.controller().claim(forged.action.key))
                with self.assertRaises(ValueError):
                    self.controller().reserve(forged.action.key, "coding", {}, usage, 2)
            self.assertEqual(self.restore(final).remaining, 2)
            self.assertEqual(len(self.provider.calls), 1)
            execute.assert_called_once()
        summary = self.controller().summary("ok")
        self.assertEqual(summary["attempts"], 2)
        self.assertEqual(summary["metrics"]["tokens"], 2)
        self.assertEqual(summary["metrics"]["cost"], 4)
        self.assertIsNone(summary["failure_reason"])
