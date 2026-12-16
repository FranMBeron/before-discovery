from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.planning import Policy
from harness.runtime import Runtime
from ledger import digest
from sky_task import OffsetPlanner, SkyDomain, drive
from synthetic_sky import make_scene, sky_tools


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def setup_scene(self, name, *, trial_limit=30, policy=Policy(5, 4096, 3), **scene):
        tools = sky_tools(make_scene(**scene))
        args = (self.root / name, "adaptive", digest("policy"), tools, trial_limit, policy)
        return (lambda resume=False: Runtime(*args, domain=SkyDomain(), resume=resume)), tools

    def test_direction_comes_from_observations_not_trial_order_or_labels(self):
        for dx in (-4, 4, 0, None):
            create, tools = self.setup_scene(str(dx), seed=7, dx=dx or 0,
                                             injected=dx is not None, flux=50., frames=7)
            with self.subTest(dx=dx), patch.object(tools, "execute", wraps=tools.execute) as execute:
                runtime = create()
                drive(runtime, OffsetPlanner(tools.input_sha256))
                attempts = [c.args[1]["dx"] for c in execute.call_args_list]
                if dx is None:
                    self.assertEqual(attempts, [0, 2, -2])
                    self.assertEqual(runtime.status, "abstained")
                    self.assertTrue(runtime.stop_reason)
                    self.assertIsNone(runtime.result)
                else:
                    self.assertEqual(attempts, [0, 2, -2, dx] if dx else [0])
                    self.assertEqual(runtime.stop_reason, "prediction matched")
                    self.assertGreater(runtime.result["flux"], 35)
                if dx:
                    self.assertIn('"supported":false', runtime.context)
                    self.assertEqual(runtime.remaining, 22)
                with patch.object(OffsetPlanner, "propose", side_effect=AssertionError):
                    replay = create(True)
                    drive(replay, OffsetPlanner(tools.input_sha256))
                    self.assertEqual(execute.call_count, len(attempts))
                    self.assertEqual(replay.context, runtime.context)
                    self.assertEqual(replay.remaining, runtime.remaining)
                    self.assertEqual(replay.result, runtime.result)

    def test_interruption_at_prepare_and_after_worker_return(self):
        create, tools = self.setup_scene("restart", seed=7, dx=4, flux=50., frames=7)
        before = create()
        self.assertTrue(before.prepare_next())
        self.assertEqual(before.remaining, 27)
        planner = OffsetPlanner(tools.input_sha256)
        recovered = create(True)
        captured = []
        def lose_ack(action, used, receipt):
            if action.key.startswith("tool-"):
                captured.append((action, used, receipt))
                raise InterruptedError
            return Runtime.reconcile(recovered, action, used, receipt)

        with patch.object(tools, "execute", wraps=tools.execute) as execute:
            with patch.object(recovered, "reconcile", side_effect=lose_ack), self.assertRaises(InterruptedError):
                drive(recovered, planner)
            resumed = create(True)
            self.assertEqual(resumed.status, "pending")
            drive(resumed, planner)
            self.assertEqual(execute.call_count, 1)
            self.assertTrue(resumed.reconcile(*captured[0]))
            self.assertFalse(resumed.reconcile(*captured[0]))
            drive(resumed, planner)
            self.assertEqual(execute.call_count, 4)
            self.assertEqual(resumed.remaining, 22)
            self.assertEqual(resumed.status, "complete")

    def test_no_repeat_after_failed_coverage_or_truncated_memory(self):
        for size, limit, reason in ((11, 4096, "coverage"), (25, 512, "history"), (25, 1, "history")):
            with self.subTest(size=size, limit=limit):
                create, tools = self.setup_scene(str(limit), policy=Policy(5, limit, 3),
                                                 seed=4, size=size, frames=7, injected=False)
                runtime = create()
                with patch.object(tools, "execute", wraps=tools.execute) as execute:
                    drive(runtime, OffsetPlanner(tools.input_sha256))
                    attempts = [c.args[1]["dx"] for c in execute.call_args_list]
                    self.assertEqual(len(attempts), len(set(attempts)))
                self.assertLessEqual(len(runtime.context.encode()), limit)
                self.assertEqual(runtime.status, "abstained")
                self.assertIn(reason, create(True).stop_reason)

    def test_competing_claim_and_delayed_receipts(self):
        create, tools = self.setup_scene("race", seed=5, injected=False)
        one = create()
        one.prepare_next()
        other = create(True)
        with self.assertRaises(ValueError):
            other.reconcile(other._request.action, 1, {"failed": True})
        request = one.claim_prepared()
        with self.assertRaises(ValueError):
            other.claim_prepared()
        self.assertIsNone(create(True).claim_prepared())
        proposal, used = OffsetPlanner(tools.input_sha256).propose("", 3)
        one.submit(request.action, used, proposal)
        one.prepare_next()
        self.assertFalse(one.submit(request.action, used, proposal))
        with self.assertRaises(ValueError):
            one.submit(request.action, used + 1, proposal)
        self.assertTrue(one.execute_prepared())
        self.assertFalse(one.execute_prepared())

    def test_exhaustion_does_not_create_unfunded_attempts(self):
        create, tools = self.setup_scene("limit", trial_limit=4, seed=4, injected=False)
        runtime = create()
        drive(runtime, OffsetPlanner(tools.input_sha256))
        self.assertEqual(runtime.status, "budget_exhausted")
        self.assertEqual(runtime.steps, 1)
        self.assertEqual(create(True).remaining, 2)
