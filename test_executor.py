"""Offline admission, interruption and integrated FITS replay checks."""
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from executor import Dependencies, _open, execute, prepare
import executor_policy as policy
from executor_recovery import Journal
from executor_resources import LIMITS
from executor_slot import drive
from ledger import digest


class LostController(Exception):
    pass


class TrialTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.raw = b"invented"
        self.job = dict(arm="A", tools=False, scenario="abstain", session="slot",
                        input_sha256=sha256(self.raw).hexdigest())
        self.path = self.root / "trial"
        self.home = self.root / "workspace"
        self.limits = LIMITS.copy()
        self.journal = Journal(self.path, self.job, create=True)

    def run_slot(self, **options):
        self.journal = Journal(self.path, self.job)
        return drive(Dependencies(), digest("protocol"), self.job, self.raw,
                     self.limits, self.home, self.journal, **options)

    def reopen(self, status):
        before = self.journal.records
        with patch("subprocess.Popen", side_effect=AssertionError("redispatch")):
            for verify in (False, True):
                self.run_slot(verify=verify)
                self.assertEqual(status, self.journal.outcome["status"])
                self.assertEqual(before, self.journal.records)

    def test_rejected_registered_operation_is_charged(self):
        with patch.object(policy, "scripted", return_value=dict(op="stack", value=2)):
            self.run_slot()
        self.reopen("rejected")
        self.assertEqual(self.journal.outcome["observed"]["cost"], 2)
        self.assertEqual(len(self.journal.records), 2)

    def test_denied_turn_stays_in_denominator(self):
        self.limits["cost"] = 0
        self.run_slot()
        self.reopen("budget_exhausted")
        self.assertEqual(len(self.journal.records), 1)

    def test_pre_dispatch_cancellation(self):
        event = Event()
        event.set()
        self.run_slot(cancel=event)
        self.reopen("cancelled")
        self.assertEqual(self.journal.records, [])

    def test_lost_receipt_stays_pending(self):
        def stop(stage, job, request):
            if stage == "returned" and request["kind"] == "coding":
                raise LostController
        with self.assertRaises(LostController):
            self.run_slot(checkpoint=stop)
        self.run_slot()
        self.reopen("pending")
        self.assertEqual(self.journal.records[-1]["stage"], "claimed")

    def test_missing_edit_after_record_blocks_settlement(self):
        def stop(stage, job, request):
            if stage == "recorded" and request["kind"] == "coding":
                raise LostController
        with self.assertRaises(LostController):
            self.run_slot(checkpoint=stop)
        (self.home / "policy.json").unlink()
        with patch("subprocess.Popen", side_effect=AssertionError("dispatched")):
            with self.assertRaises(ValueError):
                self.run_slot()
        self.assertEqual(self.journal.records[-1]["stage"], "recorded")

    def test_partial_setup_never_publishes_worker_directory(self):
        with patch("executor_workspace._write", side_effect=LostController):
            with self.assertRaises(LostController):
                self.run_slot()
        self.assertFalse(self.home.exists())
        self.run_slot()
        self.reopen("pending")

    def test_known_overrun_is_retained_after_interruption(self):
        import time
        self.limits["wall_seconds"] = 0.2

        def stop(stage, job, request):
            if stage == "returned":
                time.sleep(0.25)
            if stage == "recorded":
                raise LostController
        with self.assertRaises(LostController):
            self.run_slot(checkpoint=stop)
        self.run_slot()
        self.reopen("budget_exhausted")
        self.assertGreater(self.journal.outcome["observed"]["wall_seconds"], 0.2)

    def test_raw_access_is_common_stack_is_additive(self):
        self.assertEqual(set(policy.operations(True)) - set(policy.operations(False)), {"stack"})
        for capabilities in (True, False):
            policy.validate(dict(op="raw", value=2), capabilities)
            for decision in (dict(op="raw", value=True), dict(op="edit", value=2),
                             dict(op="stack", value=0, cmd="unexpected")):
                with self.assertRaises(ValueError):
                    policy.validate(decision, capabilities)

    def test_score_requires_a_pass_on_the_last_edited_policy(self):
        from executor_report import calibrated
        rows = [dict(op="edit", result=dict(digest="correct")),
                dict(op="test", result=dict(digest="correct", passed=True))]
        self.assertTrue(calibrated(rows))
        rows.append(dict(op="edit", result=dict(digest="different")))
        self.assertFalse(calibrated(rows))
        rows.append(rows[1])
        self.assertFalse(calibrated(rows))
