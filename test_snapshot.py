"""The fake JSONL boundary must prove the same snapshot as preflight."""
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import campaign
from codex_transport import CodexError, CodexTransport
from ledger import digest
import test_campaign
from test_preflight import fixture
import test_codex_transport as fake
import test_codex_runtime as scenario


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.cli = fake.TransportTests()
        self.addCleanup(self.cli.doCleanups)
        self.cli.setUp()

    def test_canonical_snapshot_accepted_and_alias_only_rejected(self):
        settings = fixture()["model"]
        self.cli.fake(fake.events(identity=dict(fake.IDENTITY, model=settings["revision"])))
        reply = self.cli.transport().request("fixture", 15)
        self.assertEqual(reply.observed["model"], settings["revision"])
        self.cli.fake(fake.events(identity=dict(fake.IDENTITY, model="gpt-6.3-astra")))
        with self.assertRaises(CodexError):
            self.cli.transport().request("fixture", 15)

    def test_no_pin_no_dispatch(self):
        self.cli.fake()
        with self.assertRaises(ValueError):
            CodexTransport(self.cli.cli, fake.SCHEMA, enabled=True).propose("", 15)
        self.assertFalse(self.cli.trace.exists())

    def test_frozen_slot_admits_only_its_schema_and_executable_and_replays_without_cli(self):
        sample = test_campaign.CampaignTests()
        self.addCleanup(sample.doCleanups)
        sample.setUp()
        self.cli.fake()
        sample.artifacts.update(provider=self.cli.cli.read_bytes(),
                                schema=json.dumps(fake.SCHEMA, sort_keys=True,
                                                  separators=(",", ":")).encode())
        spec = sample.build()
        with TemporaryDirectory() as parent:
            probes = campaign.synthetic_evidence(spec, parent)
            frozen = campaign.validate_campaign(
                spec, digest(spec), sample.artifacts, sample.tools, sample.tools.domain,
                probes, digest(probes), parent=parent)
        trial = next(iter(probes["slots"].values()))["session"]
        with self.assertRaises(ValueError):
            frozen.planner_binding(digest("unassigned"), "plan-0", fake.SCHEMA)
        with self.assertRaises(ValueError):
            frozen.planner_binding(trial, "plan-0", scenario.ACTION)
        options = frozen.planner_binding(trial, "plan-0", fake.SCHEMA)
        with patch("subprocess.Popen", side_effect=AssertionError):
            disabled = CodexTransport(self.cli.cli, fake.SCHEMA, **options)
            with self.assertRaises(CodexError):
                disabled.request("fixture", 15)
            with self.assertRaises(ValueError):
                CodexTransport(self.cli.cli, fake.SCHEMA, enabled=True, **options).request(
                    "fixture", sample.limits["tokens"] + 1)
        reply = CodexTransport(self.cli.cli, fake.SCHEMA, enabled=True, **options).request("fixture", 15)
        self.assertEqual(reply.receipt["campaign_sha256"], frozen.sha256)
        self.assertEqual(reply.receipt["settings"], frozen.settings)
        self.cli.fake(fake.events('{"choice":"second"}'))
        with self.assertRaises(CodexError):
            CodexTransport(self.cli.cli, fake.SCHEMA, enabled=True, **options).request("fixture", 15)
        self.cli.cli.unlink()
        fresh = CodexTransport(self.cli.cli, fake.SCHEMA, **options)
        fresh.verify(reply.receipt, digest(reply.receipt), "fixture", 15, reply.proposal)
        self.assertEqual(len(self.cli.trace.read_text().splitlines()), 1)

    def test_missing_or_changed_identity_never_succeeds(self):
        for key in fake.IDENTITY:
            incomplete = fake.IDENTITY.copy()
            del incomplete[key]
            self.cli.fake(fake.events(identity=incomplete))
            with self.subTest(key=key), self.assertRaises(CodexError):
                self.cli.transport().request("fixture", 15)
        for override in (
                {"model": "gpt-6.3-astra-2001-02-01"}, {"model_provider": "fallback"},
                {"fallback": 0}, {"fallback": True}, {"context_window": 8192.0},
                {"sampling": dict(temperature=0, top_p=True, seed=None)},
                {"sampling": dict(temperature=0, top_p=1.0)}, {"unobservable": []},
                {"request_sha256": digest("other")}, {"service_tier": "other"}):
            self.cli.fake(fake.events(identity=dict(fake.IDENTITY, **override)))
            with self.subTest(override=override), self.assertRaises(CodexError):
                self.cli.transport().request("fixture", 15)

    def test_receipt_bound_to_claim_and_not_redispatchable(self):
        self.cli.fake()
        scope = dict(trial="opaque", action="plan-0", campaign_sha256=digest("campaign"))
        provider = self.cli.transport(**scope)
        reply = provider.request("context", 15)
        for key, value in scope.items():
            self.assertEqual(reply.receipt[key], value)
        self.assertEqual(reply.receipt["usage"], reply.usage)
        self.assertEqual(reply.receipt["allowance"], 15)
        self.assertEqual(reply.receipt["proposal_sha256"], digest(reply.proposal))
        pin = digest(reply.receipt)
        provider.verify(reply.receipt, pin, "context", 15, reply.proposal)
        with self.assertRaises(CodexError):
            provider.request("context", 15)
        for change in (dict(trial="other"), dict(action="plan-1"),
                       dict(campaign_sha256=digest("other"))):
            other = self.cli.transport(**{**scope, **change})
            with self.assertRaises(ValueError):
                other.verify(reply.receipt, pin, "context", 15, reply.proposal)
        with self.assertRaises(ValueError):
            provider.verify(reply.receipt, pin, "changed", 15, reply.proposal)
        forged = dict(reply.receipt, usage=dict(reply.usage, input_tokens=5))
        with self.assertRaises(ValueError):
            provider.verify(forged, pin, "context", 15, reply.proposal)
        self.assertEqual(len(self.cli.trace.read_text().splitlines()), 1)

    def test_unknown_usage_retains_scope_and_blocks_duplicate(self):
        self.cli.fake(fake.events(usage=None))
        provider = self.cli.transport(trial="opaque", action="plan-0")
        with self.assertRaises(CodexError) as failed:
            provider.request("fixture", 15)
        receipt = failed.exception.receipt
        self.assertEqual((receipt["trial"], receipt["action"]), ("opaque", "plan-0"))
        self.assertIsNone(receipt["usage"]["input_tokens"])
        self.assertIsNone(receipt["proposal_sha256"])
        with self.assertRaises(CodexError):
            provider.request("fixture", 15)
        self.assertEqual(len(self.cli.trace.read_text().splitlines()), 1)

    def test_closed_alternatives_continue_then_abstain_in_actual_runtime(self):
        case = scenario.CodexRuntimeTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        runtime = case.runtime()
        decision = case.proposal(stop="continue")
        first = runtime.reserve_next()
        proposal, cost = case.dispatch(first, decision)
        self.assertTrue(runtime.submit(first.action, cost, proposal))
        self.assertTrue(runtime.prepare_next())
        self.assertTrue(runtime.execute_prepared())
        ref = json.loads(runtime.context.splitlines()[0])["ref"]
        second = runtime.reserve_next()
        abstain = {"abstain": "incomplete controls", "refs": [ref]}
        proposal, cost = case.dispatch(second, abstain)
        self.assertTrue(runtime.submit(second.action, cost, proposal))
        self.assertEqual((case.runtime(True).status, runtime.remaining), ("abstained", 20))
        for mixed in (dict(abstain, name="stack.v1"), dict(decision, abstain="bad"),
                      dict(abstain, refs=[1])):
            self.cli.fake(fake.events(json.dumps(mixed)))
            with self.assertRaises(CodexError):
                self.cli.transport(schema=scenario.ACTION).request("", 15)
