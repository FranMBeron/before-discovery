"""Additional offline faults at the durable prepared/claimed boundary."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from harness.checkpoint import TrialStore
from harness.planning import Policy
from harness.runtime import Runtime
from ledger import atomic_write, digest
from sky_task import OffsetPlanner, SkyDomain, drive
from synthetic_sky import make_scene, sky_tools


class DispatchFaultTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "state.json"
        self.tools = sky_tools(make_scene(8, flux=100.0))
        self.planner = OffsetPlanner(self.tools.input_sha256)

    def runtime(self, *, resume=False, cap=3):
        return Runtime(self.path, "local", digest("protocol"), self.tools, 9,
                       Policy(3, 1024, cap), domain=SkyDomain(), resume=resume)

    def test_too_small_planning_cap_never_claims_or_calls(self):
        runtime = self.runtime(cap=1)
        with patch.object(self.planner, "propose", wraps=self.planner.propose) as call:
            with self.assertRaises(ValueError):
                drive(runtime, self.planner)
            call.assert_not_called()
        recovered = self.runtime(resume=True, cap=1)
        self.assertEqual((recovered.status, recovered.remaining), ("ready", 9))

    def test_malformed_action_ids_fail_validation_without_altering_reservations(self):
        store = TrialStore.create(self.path, "local", digest("protocol"), digest("fixture"), 9)
        original = self.path.read_bytes()
        for action in (None, "plan", {}, False):
            with self.subTest(action=action, method="claim"), self.assertRaises(ValueError):
                store.claim(action)
            with self.subTest(action=action, method="close"), self.assertRaises(ValueError):
                store.close(action, 0, {"failed": True})
        self.assertEqual(self.path.read_bytes(), original)

    def test_interrupted_claim_before_replacement_keeps_prepared_work_dispatchable(self):
        runtime = self.runtime()
        self.assertTrue(runtime.prepare_next())
        with patch("ledger.os.replace", side_effect=InterruptedError), self.assertRaises(InterruptedError):
            runtime.claim_prepared()
        recovered = self.runtime(resume=True)
        self.assertEqual((recovered.status, recovered.remaining), ("prepared", 6))
        with patch.object(self.planner, "propose", wraps=self.planner.propose) as call:
            drive(recovered, self.planner)
            call.assert_called_once()
        self.assertEqual((recovered.status, recovered.remaining), ("complete", 7))

    def test_interrupted_claim_after_replacement_requires_reconciliation(self):
        def interrupt(path, value):
            atomic_write(path, value)
            raise InterruptedError

        runtime = self.runtime()
        runtime.prepare_next()
        with patch("harness.checkpoint.atomic_write", side_effect=interrupt), self.assertRaises(InterruptedError):
            runtime.claim_prepared()
        with self.assertRaisesRegex(ValueError, "stale"):
            runtime.claim_prepared()
        recovered = self.runtime(resume=True)
        with patch.object(self.planner, "propose", side_effect=AssertionError):
            drive(recovered, self.planner)
        self.assertIsNone(recovered.claim_prepared())
        self.assertEqual((recovered.status, recovered.remaining), ("pending", 6))

    def test_competing_claims_dispatch_one_tool_and_charge_one_plan(self):
        runtime = self.runtime()
        runtime.prepare_next()
        plan = runtime.claim_prepared()
        reply, used = self.planner.propose(plan.payload["context"], plan.tokens)
        runtime.submit(plan.action, used, reply)
        self.assertTrue(runtime.prepare_next())
        other = self.runtime(resume=True)
        barrier = Barrier(2)

        def attempt(worker):
            barrier.wait(timeout=5)
            try:
                return worker.execute_prepared()
            except ValueError as error:
                self.assertIn("stale", str(error))
                return False

        with patch.object(self.tools, "execute", wraps=self.tools.execute) as execute:
            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertCountEqual(pool.map(attempt, [runtime, other]), [True, False])
            execute.assert_called_once()
        recovered = self.runtime(resume=True)
        self.assertFalse(recovered.submit(plan.action, used, reply))
        self.assertEqual((recovered.status, recovered.remaining), ("complete", 7))
