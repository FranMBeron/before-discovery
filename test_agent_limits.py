"""Integrated budget admission and partial receipts on all coding routes."""
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from agent_audit import observe
from agent_control import Trial
from dispatch_ledger import DispatchLedger
from offline_campaign import Fixture


class AgentLimits(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.fixture = Fixture(2, -4, secrets.token_hex(32))
        _, self.evidence, _ = self.fixture.prepare(self.root)

    def trial(self, i, fault=None, cancel=None, **changes):
        job = self.fixture.spec["assignments"][i]
        slot = job["workspace"]
        probe = self.evidence["slots"][slot]
        request = self.fixture.request(job, probe)
        request["limits"].update(changes)
        trial = Trial(job, request, self.fixture.image, probe, self.root / "slots" / slot,
                      self.root / ("book-" + slot), fault=fault, cancel=cancel)
        row = trial.run()
        obs = observe(row, self.fixture.pin, request["limits"])
        return row, obs, DispatchLedger(*trial.args, resume=True)

    def test_aggregate_cost_or_tokens_exhausted_before_next_provider(self):
        for i, caps in enumerate([dict(cost=2)]*3 + [dict(tokens=2)]*3):
            row, obs, book = self.trial(i, **caps)
            self.assertEqual(row["status"], "budget_exhausted")
            self.assertEqual(obs["metrics"]["cost"], 2)
            self.assertEqual(obs["metrics"]["tokens"], 2)
            self.assertEqual([r["kind"] for r in book.records], ["setup", "provider", "coding"])
            self.assertIsNone(book.pending)

    def test_cleanup_exposes_partial_measured_usage_without_releasing_claim(self):
        for i, fault in enumerate(("lost", "claimed", "partial", "cancel", "timeout")):
            row, obs, book = self.trial(i, fault)
            self.assertIsNotNone(book.pending)
            self.assertFalse(book.claim(book.pending["action"]))
            self.assertIsNone(obs["metrics"]["cost"])
            self.assertIsNone(obs["metrics"]["tokens"])
            self.assertGreater(obs["metrics"]["cpu_seconds"], 0)
            self.assertGreater(obs["metrics"]["memory_bytes"], 0)
            self.assertGreater(obs["metrics"]["data_bytes"], 0)
            self.assertEqual(obs["metrics"]["wall_seconds"], row["elapsed"])
            self.assertIsNotNone(obs["failure_reason"])

    def test_pre_spawn_deadline_cpu_and_data_denials(self):
        with patch("subprocess.Popen", side_effect=AssertionError):
            for i, cap in enumerate((dict(wall_seconds=1e-10), dict(cpu_seconds=1e-10), dict(data_bytes=1))):
                row, obs, book = self.trial(i, **cap)
                self.assertIn(row["status"], ("budget_exhausted", "timeout"))
                self.assertEqual(obs["attempts"], 0)
            row, obs, _ = self.trial(3, cancel=lambda: True)
            self.assertEqual(row["status"], "interrupted")
            self.assertEqual(obs["attempts"], 0)

    def test_observed_memory_excess_ends_before_first_provider(self):
        for i in range(3):
            row, obs, _ = self.trial(i, memory_bytes=1)
            self.assertEqual(row["status"], "budget_exhausted")
            self.assertIn("memory_bytes", obs["exceeded"])
            self.assertEqual(obs["attempts"], 0)

    def test_runtime_cannot_reallocate_ordinary_calls_or_failed_attempts(self):
        import json
        jobs = self.fixture.spec["assignments"]
        for b, fault in enumerate((None, "retry")):
            i = next(i for i, j in enumerate(jobs) if j["arm"] == "C" and j["block"] == b)
            row, obs, _ = self.trial(i, fault)
            self.assertEqual(row["status"], "ok")
            checkpoint = json.loads(row["checkpoint"])
            cost = obs["metrics"]["tokens"]
            self.assertEqual(cost, 12 + 2*b)
            spent = sum(r["used"] for r in checkpoint["records"])
            self.assertEqual(checkpoint["token_limit"] - spent,
                             self.fixture.spec["limits"]["tokens"] - cost)

    def test_stalls_cancel_and_truncate_at_actual_grant_boundary(self):
        from offline_process import Channel
        grant = Channel.grant
        for index, (fault, mode, status) in enumerate((
                ("partial", "partial", "crash"), ("timeout", "stall", "timeout"),
                ("cancel", "stall", "interrupted"))):
            seen = []
            children = []

            def track(channel, action, **kwargs):
                seen.append(kwargs.get("mode"))
                children.append(channel.process)
                return grant(channel, action, **kwargs)

            with self.subTest(fault=fault), patch.object(Channel, "grant", track):
                row, obs, book = self.trial(index, fault)
                self.assertEqual(row["status"], status)
                self.assertEqual(seen[-1], mode)
                self.assertIsNone(book.pending["receipt"])
                self.assertIsNone(obs["metrics"]["tokens"])
                self.assertIsNotNone(children[-1].returncode)
                self.assertTrue(children[-1].stdin.closed and children[-1].stdout.closed)
