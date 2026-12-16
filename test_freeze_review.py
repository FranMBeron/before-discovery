"""Independent adversarial review of the disposable, one-shot planner boundary."""
from unittest.mock import patch
import unittest

from codex_transport import CodexError
from ledger import digest
import test_codex_transport as fake


class SnapshotReviewTests(unittest.TestCase):
    def setUp(self):
        self.cli = fake.TransportTests()
        self.addCleanup(self.cli.doCleanups)
        self.cli.setUp()

    def test_executable_changed_after_binding_is_rejected_before_process_creation(self):
        self.cli.fake()
        provider = self.cli.transport()
        self.cli.fake(fake.events('{"choice":"second"}'))
        with self.assertRaises((ValueError, CodexError)):
            provider.request("fixture", 15)
        self.assertFalse(self.cli.trace.exists())

    def test_replaced_validator_cannot_override_frozen_schema(self):
        self.cli.fake(fake.events('{"other":true}'))
        provider = self.cli.transport()
        with patch.object(provider, "matches", return_value=True):
            with self.assertRaises((ValueError, CodexError)):
                provider.request("fixture", 15)

    def test_replaced_validator_cannot_replay_out_of_schema_receipt(self):
        self.cli.fake()
        provider = self.cli.transport()
        reply = provider.request("fixture", 15)
        altered = {"other": True}
        receipt = dict(reply.receipt, proposal_sha256=digest(altered))
        with patch.object(provider, "matches", return_value=True):
            with self.assertRaises(ValueError):
                provider.verify(receipt, digest(receipt), "fixture", 15, altered)

    def test_reject_usage_impossible_under_verified_context_window(self):
        window = fake.SETTINGS["context_window"]
        self.cli.fake(fake.events(usage=dict(input_tokens=window, output_tokens=2)))
        with self.assertRaises((ValueError, CodexError)):
            self.cli.transport().request("fixture", window + 2)

    def test_replay_checks_actual_usage_against_bound_context_window(self):
        self.cli.fake()
        provider = self.cli.transport()
        reply = provider.request("fixture", 15)
        # Recommit a physically impossible window even with a matching
        # allowance. Use an otherwise internally consistent request.
        window = fake.SETTINGS["context_window"]
        allowance = window + 2
        excluded = {"observed", "usage", "request_sha256", "proposal_sha256", "status"}
        binding = {k: v for k, v in reply.receipt.items() if k not in excluded}
        binding["allowance"] = allowance
        binding["request_sha256"] = digest(binding)
        observed = dict(reply.observed, request_sha256=binding["request_sha256"])
        usage = dict(reply.usage, input_tokens=window, output_tokens=2)
        receipt = dict(reply.receipt, **binding, observed=observed, usage=usage)
        with self.assertRaises(ValueError):
            provider.verify(receipt, digest(receipt), "fixture", allowance, reply.proposal)


class WorkspaceReviewTests(unittest.TestCase):
    def setUp(self):
        import test_campaign
        self.fixture = test_campaign.CampaignTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()

    def test_writable_parent_disqualifies_otherwise_clean_slots(self):
        parent = self.fixture.parent
        mode = parent.stat().st_mode & 0o777
        try:
            parent.chmod(0o777)
            with self.assertRaises(ValueError):
                self.fixture.validate()
        finally:
            parent.chmod(mode)

    def test_unrelated_domain_instance_cannot_supply_active_validators(self):
        domain = self.fixture.tools.domain
        other = type(domain)()
        for name in ("validate_prediction", "assess"):
            with self.subTest(name=name), patch.object(domain, name, getattr(other, name)):
                with self.assertRaises(ValueError):
                    self.fixture.validate()


class MissionCampaignReviewTests(unittest.TestCase):
    def test_freeze_actual_mission_registry_and_reject_swapped_exposure_closure(self):
        from importlib.util import find_spec
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory

        import campaign
        import test_campaign
        from mission_domain import MissionDomain
        from mission_fixture import invented_inputs
        from mission_tools import mission_tools

        if find_spec("astropy") is None:
            self.skipTest("optional Astropy unavailable")
        sample = test_campaign.CampaignTests()
        self.addCleanup(sample.doCleanups)
        sample.setUp()
        inputs = invented_inputs(101)
        registry = mission_tools(inputs, inputs.sha256)
        domain = MissionDomain()
        artifacts = dict(sample.artifacts,
                         raw_inputs=json.dumps(inputs.manifest, sort_keys=True, separators=(",", ":")).encode(),
                         tools=Path(__file__).with_name("mission_tools.py").read_bytes(),
                         domain=Path(__file__).with_name("mission_domain.py").read_bytes())
        spec = campaign.build_campaign(101, sample.limits, sample.settings, artifacts, registry,
                                       domain, harness_commit="d" * 40, nonce=digest("science"))
        with TemporaryDirectory() as tmp:
            evidence = campaign.synthetic_evidence(spec, tmp)

            def validate():
                return campaign.validate_campaign(spec, digest(spec), artifacts, registry, domain,
                                                  evidence, digest(evidence), parent=tmp)

            self.assertEqual(validate().sha256, digest(spec))
            other = invented_inputs(202, injected=False)
            swapped = mission_tools(other, other.sha256)
            with patch.object(registry, "_operations", swapped._operations):
                with self.assertRaises(ValueError):
                    validate()
