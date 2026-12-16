from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fixture_tools import SyntheticTools
from harness.budget import ActionId
from harness.planning import Policy
from harness.runtime import Runtime
from ledger import digest


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "state.json"
        self.tools = SyntheticTools({"samples": [2, 5, 4], "controls": [1, -1, 1]})
        self.args = (self.path, "local", digest("pilot"), self.tools, 12, Policy(2, 512, 4))
        self.runtime = Runtime(*self.args)
        self.plan = dict(name="pair_sum.v1", prediction=7, refs=[], stop="match",
                         arguments=dict(input_sha256=self.tools.input_sha256, index=0),
                         max_tokens=3)
        self.receipt = {"proposal": self.plan}

    def resume(self):
        return Runtime(*self.args, resume=True)

    def plan_once(self, runtime, plan):
        call = runtime.reserve_next()
        self.assertEqual(call.kind, "plan")
        runtime.reconcile(call.action, 2, {"proposal": plan})
        return runtime.reserve_next()

    def test_unknown_outcome_blocks_repeat_and_replay_needs_no_worker(self):
        call = self.runtime.reserve_next()
        resumed = self.resume()
        self.assertEqual(resumed.status, "pending")
        self.assertIsNone(resumed.reserve_next())
        with self.assertRaises(ValueError):
            resumed.reconcile(ActionId("other", call.action.key), 2, self.receipt)
        for usage in (None, 5):
            with self.assertRaises(ValueError):
                resumed.reconcile(call.action, usage, self.receipt)
        self.assertEqual(self.resume().remaining, 8)
        resumed.reconcile(call.action, 2, self.receipt)
        work = self.resume().reserve_next()
        self.assertEqual(work.kind, "tool")
        self.assertEqual(work.payload, self.plan)
        resumed = self.resume()
        self.assertIsNone(resumed.reserve_next())
        result = {"result": {"value": 7, "control": 0}}
        with self.assertRaises(ValueError):
            resumed.reconcile(work.action, 1, {"result": {"value": True, "control": 0}})
        self.assertTrue(resumed.reconcile(work.action, 1, result))
        with patch.object(self.tools, "execute", side_effect=AssertionError):
            replay = self.resume()
            self.assertFalse(replay.reconcile(work.action, 1, result))
            self.assertEqual(replay.status, "complete")
            self.assertEqual(replay.result, result["result"])
            self.assertIsNone(replay.reserve_next())
            self.assertEqual(replay.remaining, 9)
            self.assertEqual(replay.context, resumed.context)

    def test_rejections_charge_planning_without_dispatch(self):
        for changes in ({"command": "no"}, {"max_tokens": 11}, {"refs": ["foreign"]}):
            args = (self.path.with_suffix("." + next(iter(changes))), *self.args[1:])
            runtime = Runtime(*args)
            request = runtime.reserve_next()
            runtime.submit(request.action, 2, {**self.plan, **changes})
            replay = Runtime(*args, resume=True)
            self.assertEqual(replay.status, "rejected")
            self.assertEqual(replay.remaining, 10)
            self.assertIsNone(replay.reserve_next())

    def test_failure_and_unmatched_prediction_stop_at_step_bound(self):
        work = self.plan_once(self.runtime, self.plan)
        self.runtime.reconcile(work.action, 1, {"failed": True})
        replay = self.resume()
        self.assertIn('"failed":true', replay.context)
        self.assertLessEqual(len(replay.context.encode()), 512)
        work = self.plan_once(replay, dict(self.plan, prediction=2))
        replay.reconcile(work.action, 3, {"result": {"value": 7, "control": 0}})
        self.assertEqual(self.resume().status, "step_limit")
        self.assertIsNone(replay.reserve_next())
        self.assertEqual(replay.remaining, 4)

    def test_mandatory_control_does_not_stop_on_match_or_bypass_step_limit(self):
        for i in range(2):
            work = self.plan_once(self.runtime, dict(self.plan, stop="continue"))
            self.runtime.reconcile(work.action, 0, {"result": {"value": 7, "control": 0}})
            self.runtime = self.resume()
            self.assertEqual(self.runtime.steps, i + 1)
            self.assertIsNone(self.runtime.result)
            self.assertEqual(self.runtime.status, "ready" if i == 0 else "step_limit")
        self.assertIsNone(self.runtime.reserve_next())
        self.assertEqual(self.runtime.remaining, 8)

    def test_resume_binds_policy_and_caps_before_dispatch(self):
        with self.assertRaises(ValueError):
            Runtime(*self.args[:-1], Policy(3, 512, 4), resume=True)
        small = Runtime(self.path.with_suffix(".small"), *self.args[1:4], 3, self.args[5])
        self.assertIsNone(small.reserve_next())
        self.assertEqual(small.status, "budget_exhausted")

    def test_registry_input_drift_cannot_poison_checkpoint(self):
        original = self.tools.input_sha256
        with patch.object(self.tools, "_digest", digest("other")):
            with self.assertRaises(ValueError):
                self.runtime.reserve_next()
        self.assertEqual(self.tools.input_sha256, original)
        request = self.runtime.reserve_next()
        with patch.object(self.tools, "_digest", digest("other")):
            with self.assertRaises(ValueError):
                self.runtime.submit(request.action, 2, self.plan)
        self.assertEqual(self.resume().status, "pending")
        self.assertTrue(self.resume().submit(request.action, 2, self.plan))

    def test_retried_submission_and_unconditional_stop_after_failure(self):
        proposal = dict(self.plan, stop="always")
        action = self.runtime.reserve_next().action
        self.assertTrue(self.runtime.submit(action, 2, proposal))
        self.assertFalse(self.resume().submit(action, 2, proposal))
        with self.assertRaises(ValueError):
            self.runtime.submit(action, 2, self.plan)
        work = self.runtime.reserve_next()
        self.runtime.reconcile(work.action, 1, {"failed": True})
        self.assertEqual(self.resume().status, "failed")
        self.assertIsNone(self.runtime.reserve_next())
        self.assertFalse(self.resume().submit(action, 2, proposal))

    def test_repeated_rejected_reply_stays_rejected(self):
        request = self.runtime.reserve_next()
        self.runtime.submit(request.action, 2, {"unknown": 1})
        self.assertFalse(self.resume().submit(request.action, 2, {"unknown": 1}))
        with self.assertRaises(ValueError):
            self.resume().submit(request.action, 2, {"unknown": 2})

    def test_reused_trial_name_cannot_mix_protocol_input_or_tool_requests(self):
        foreign = Runtime(self.path.with_suffix(".other"), "local", digest("another"),
                          self.tools, 12, self.args[-1])
        wrong = foreign.reserve_next()
        correct = self.runtime.reserve_next()
        with self.assertRaises(ValueError):
            self.runtime.submit(wrong.action, 2, self.plan)
        self.runtime.submit(correct.action, 2, self.plan)
        current = self.runtime.reserve_next()
        other = Runtime(self.path.with_suffix(".diff"), *self.args[1:])
        other_work = self.plan_once(other, dict(self.plan, prediction=6))
        changed = SyntheticTools({"samples": [8, 0], "controls": [1, -1]})
        another = Runtime(self.path.with_suffix(".inputs"), *self.args[1:3], changed, *self.args[4:])
        inputs_work = self.plan_once(another, dict(self.plan, arguments={
            "index": 0, "input_sha256": changed.input_sha256}))
        for request in (other_work, inputs_work):
            with self.assertRaises(ValueError):
                self.runtime.reconcile(request.action, 1, {"result": {"value": 8, "control": 0}})
        self.assertEqual(self.resume().status, "pending")
        self.runtime.reconcile(current.action, 1, {"result": {"value": 7, "control": 0}})

    def test_non_json_provider_failure_still_charges_known_usage(self):
        request = self.runtime.reserve_next()
        self.runtime.submit(request.action, 2, {"bad": float("nan")})
        self.assertEqual(self.resume().status, "failed")
        self.assertEqual(self.resume().remaining, 10)

    def test_registry_contract_is_pinned_for_dispatch_and_resume(self):
        with patch.object(type(self.tools), "registry_sha256", digest("different tools"), create=True):
            with self.assertRaises(ValueError):
                self.runtime.reserve_next()
            with self.assertRaises(ValueError):
                self.resume()
        self.assertEqual(self.resume().remaining, 12)
