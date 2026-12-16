"""Offline planner-to-runtime boundary. Only the temporary fake CLI is invoked."""
import json
import unittest
from unittest.mock import patch

from codex_transport import CodexError, CodexTransport
from harness.planning import Policy
from harness.runtime import Runtime
from ledger import digest
from sky_task import SkyDomain
from synthetic_sky import make_scene, sky_tools
import test_codex_transport as fake_cli


def _closed(**fields):
    return {"type": "object", "additionalProperties": False,
            "required": list(fields), "properties": fields}


# The wire format checks structure. The runtime owns input, tool, unit,
# evidence and cost validation against this trial's frozen state.
MEASUREMENT = _closed(
    name={"type": "string", "enum": ["stack.v1"]},
    arguments=_closed(input_sha256={"type": "string"}, dx={"type": "integer"},
                      dy={"type": "integer"}),
    prediction=_closed(unit={"type": "string"}, min_snr={"type": "number"}),
    refs={"type": "array", "items": {"type": "string"}},
    max_tokens={"type": "integer"},
    stop={"type": "string", "enum": ["match", "always", "continue"]},
)
ABSTAIN = _closed(abstain={"type": "string"}, refs={"type": "array", "items": {"type": "string"}})
ACTION = {"type": "object", "oneOf": [MEASUREMENT, ABSTAIN]}


class CodexRuntimeTests(unittest.TestCase):
    def setUp(self):
        # Reuse the fake process and isolated environment without inheriting
        # or re-exporting another discoverable TestCase.
        self.fake = fake_cli.TransportTests()
        self.addCleanup(self.fake.doCleanups)
        self.fake.setUp()
        self.tools = sky_tools(make_scene(113, size=29, frames=6, dx=4, flux=35.))
        self.path = self.fake.root / "checkpoint"

    def runtime(self, resume=False):
        return Runtime(self.path, "fixture", digest(ACTION), self.tools, 50,
                       Policy(3, 4096, 20), resume=resume, domain=SkyDomain())

    def proposal(self, dx=0, **changes):
        action = dict(name="stack.v1", prediction={"unit": "adu", "min_snr": 15.0},
                      arguments=dict(input_sha256=self.tools.input_sha256, dx=dx, dy=0),
                      refs=[], max_tokens=1, stop="match")
        return {**action, **changes}

    def dispatch(self, request, proposal, **options):
        self.fake.fake(fake_cli.events(json.dumps(proposal), **options))
        provider = self.fake.transport(ACTION, trial=request.action.trial_id,
                                       action=request.action.key, campaign_sha256=digest(ACTION))
        return provider.propose(json.dumps(request.payload), request.tokens)

    def trace(self):
        return [json.loads(line) for line in self.fake.trace.read_text().splitlines()]

    def assert_blocked(self, runtime):
        self.assertFalse(runtime.prepare_next())
        self.assertIsNone(runtime.claim_prepared())
        self.assertIsNone(runtime.reserve_next())
        self.assertFalse(runtime.execute_prepared())

    def test_two_claimed_turns_reconcile_tools_once_across_restarts(self):
        runtime = self.runtime()
        refs = []
        with patch.object(self.tools, "execute", wraps=self.tools.execute) as execute:
            for i, dx in enumerate((0, 4), start=1):
                self.assertTrue(runtime.prepare_next())
                request = self.runtime(True).claim_prepared()
                self.assertEqual(request.kind, "plan")
                reply, usage = self.dispatch(request, self.proposal(dx, refs=refs))
                self.assertEqual(usage, 15)
                self.assertEqual(len(self.trace()), i)
                _, prompt, _, schema, *_ = self.trace()[-1]
                self.assertEqual(schema, ACTION)
                self.assertEqual(json.loads(prompt), request.payload)
                if refs:
                    self.assertIn(refs[0], request.payload["context"])

                # Lost acknowledgment after the CLI returns. Recover the
                # original receipt, then replay a duplicate acknowledgment.
                runtime = self.runtime(True)
                self.assert_blocked(runtime)
                self.assertTrue(runtime.submit(request.action, usage, reply))
                self.assertFalse(self.runtime(True).submit(request.action, usage, reply))
                self.assertTrue(runtime.prepare_next())
                runtime = self.runtime(True)
                self.assertTrue(runtime.execute_prepared())
                self.assertFalse(runtime.execute_prepared())
                self.assertEqual(execute.call_count, i)
                self.assertEqual(execute.call_args.args, ("stack.v1", reply["arguments"]))
                self.assertEqual(runtime.remaining, 50 - 15 * i)
                observation = json.loads(runtime.context.splitlines()[0])
                self.assertEqual(observation["key"], f"tool-{i - 1}")
                refs.append(observation["ref"])

            with patch.object(CodexTransport, "propose", side_effect=AssertionError):
                replay = self.runtime(True)
                self.assert_blocked(replay)
            self.assertEqual(execute.call_count, 2)
        self.assertEqual(len(self.trace()), 2)
        self.assertEqual(replay.status, "complete")
        self.assertEqual(replay.remaining, 20)
        self.assertEqual(replay.result, runtime.result)
        self.assertEqual(observation["artifact_sha256"], digest(replay.result))

    def test_schema_valid_but_invalid_actions_charge_without_tool_dispatch(self):
        for i, action in enumerate((self.proposal(dx=65), self.proposal(max_tokens=36),
                                    self.proposal(refs=[digest("foreign")]),
                                    self.proposal(prediction={"unit": "Jy", "min_snr": 15.0}))):
            with self.subTest(case=i), patch.object(self.tools, "execute", side_effect=AssertionError):
                self.path = self.fake.root / str(i)
                runtime = self.runtime()
                request = runtime.reserve_next()
                proposal, used = self.dispatch(request, action)
                self.assertEqual(proposal, action)
                self.assertTrue(runtime.submit(request.action, used, proposal))
                replay = self.runtime(True)
                self.assertFalse(replay.submit(request.action, used, proposal))
                self.assert_blocked(replay)
                self.assertEqual(replay.status, "rejected")
                self.assertEqual(replay.remaining, 35)
                records = json.loads(self.path.read_text())["records"]
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]["receipt"], {"rejected_sha256": digest(action)})
                self.assertEqual(len(self.trace()), i + 1)

    def test_known_cost_failure_charged_only_within_reservation(self):
        for i, output in enumerate((4, 10)):
            with self.subTest(output=output):
                self.path = self.fake.root / str(i)
                runtime = self.runtime()
                request = runtime.reserve_next()
                action = self.proposal(unexpected="discarded") if i == 0 else self.proposal()
                with self.assertRaises(CodexError) as failure:
                    self.dispatch(request, action, usage=dict(fake_cli.USAGE, output_tokens=output))
                usage = failure.exception.usage
                cost = usage["input_tokens"] + usage["output_tokens"]
                self.assertEqual(cost, 11 + output)
                if output == 10:
                    with self.assertRaises(ValueError):
                        runtime.reconcile(request.action, cost, {"failed": True})
                    expected = ("pending", 30)
                else:
                    self.assertTrue(runtime.reconcile(request.action, cost, {"failed": True}))
                    expected = ("failed", 35)
                replay = self.runtime(True)
                self.assertEqual((replay.status, replay.remaining), expected)
                self.assert_blocked(replay)
                self.assertNotIn("discarded", self.path.read_text())
                self.assertEqual(len(self.trace()), i + 1)

    def test_missing_usage_keeps_entire_reservation_and_blocks_redispatch(self):
        runtime = self.runtime()
        self.assertTrue(runtime.prepare_next())
        request = runtime.claim_prepared()
        with self.assertRaises(CodexError) as failure:
            self.dispatch(request, self.proposal(), usage={"input_tokens": 11})
        self.assertEqual(failure.exception.usage["input_tokens"], 11)
        self.assertIsNone(failure.exception.usage["output_tokens"])
        with self.assertRaises(ValueError):
            runtime.reconcile(request.action, None, {"failed": True})
        checkpoint = self.path.read_bytes()
        for _ in range(2):
            replay = self.runtime(True)
            self.assertEqual(replay.status, "pending")
            self.assertEqual(replay.remaining, 30)
            self.assert_blocked(replay)
        self.assertEqual(self.path.read_bytes(), checkpoint)
        self.assertEqual(len(self.trace()), 1)
