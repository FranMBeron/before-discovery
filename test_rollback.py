"""Controller ledger and C projection survive otherwise valid checkpoint rollback."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fixture_tools import SyntheticTools
from harness.budget import ActionId
from harness.planning import Policy
from harness.runtime import Runtime
from ledger import atomic_write, digest


class RollbackTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "state.json"
        self.ledger = self.path.with_name("state.json.ledger")
        self.tools = SyntheticTools({"samples": [1, 3], "controls": [0, 0]})
        self.args = (self.path, "trial", digest("protocol"), self.tools, 8, Policy(1, 512, 2))
        self.runtime = Runtime(*self.args)
        self.proposal = dict(name="pair_sum.v1", prediction=4, refs=[], stop="match",
                             arguments=dict(input_sha256=self.tools.input_sha256, index=0),
                             max_tokens=1)

    def resume(self):
        return Runtime(*self.args, resume=True)

    def test_prepared_rollback_cannot_reauthorize_completed_plan_or_tool(self):
        snapshots = []
        for kind in ("plan", "tool"):
            self.assertTrue(self.runtime.prepare_next())
            snapshots.append(self.path.read_bytes())
            request = self.runtime.claim_prepared()
            self.assertEqual(request.kind, kind)
            if kind == "plan":
                self.runtime.submit(request.action, 2, self.proposal)
            else:
                result = self.tools.execute(request.payload["name"], request.payload["arguments"])
                self.runtime.reconcile(request.action, 0, {"result": result})
        self.assertEqual(self.runtime.status, "complete")
        final = self.path.read_bytes()
        for snapshot in snapshots:
            self.path.write_bytes(snapshot)
            with self.assertRaisesRegex(ValueError, "rollback"):
                self.resume()
        self.path.write_bytes(final)
        self.assertEqual(self.resume().remaining, 6)

    def test_prepared_rollback_after_claim_recovers_pending_and_stale_writers_fail(self):
        self.runtime.prepare_next()
        prepared = self.path.read_bytes()
        stale = self.resume()
        request = self.runtime.claim_prepared()
        self.path.write_bytes(prepared)
        with self.assertRaisesRegex(ValueError, "stale"):
            stale.claim_prepared()
        recovered = self.resume()
        self.assertEqual(recovered.status, "pending")
        self.assertIsNone(recovered.claim_prepared())
        self.assertTrue(recovered.submit(request.action, 2, self.proposal))
        self.assertFalse(self.resume().submit(request.action, 2, self.proposal))

    def test_rehashed_terminal_receipt_cannot_forge_usage(self):
        request = self.runtime.reserve_next()
        self.runtime.submit(request.action, 2, self.proposal)
        fake = json.loads(self.path.read_text())
        fake.pop("sha256")
        fake["records"][-1]["used"] = 1
        atomic_write(self.path, dict(fake, sha256=digest(fake)))
        with self.assertRaises(ValueError):
            self.resume()

    def test_lost_or_aliased_sidecar_cannot_bootstrap_authority(self):
        self.runtime.prepare_next()
        moved = self.ledger.with_suffix(".old")
        self.ledger.rename(moved)
        with self.assertRaises(FileNotFoundError):
            self.resume()
        self.ledger.symlink_to(moved)
        with self.assertRaises(ValueError):
            self.runtime.claim_prepared()
        self.path.unlink()
        with self.assertRaises(FileExistsError):
            Runtime(*self.args)

    def test_projection_failure_at_each_boundary_recovers_latest_committed_state(self):
        for operation, status in (("prepare_next", "prepared"), ("claim_prepared", "pending"),
                                  ("submit", "ready")):
            args = ()
            if operation == "submit":
                claim = ActionId("trial", self.runtime.records[-1]["key"])
                args = (claim, 2, self.proposal)
            with patch("ledger.atomic_write", side_effect=InterruptedError), self.assertRaises(InterruptedError):
                getattr(self.runtime, operation)(*args)
            self.runtime = self.resume()
            self.assertEqual(self.runtime.status, status)
        self.assertEqual(self.runtime.remaining, 6)
        self.assertFalse(self.runtime.submit(claim, 2, self.proposal))
