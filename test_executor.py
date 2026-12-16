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

    def test_transient_receipt_retries_original_context_once(self):
        with patch.object(policy, "scripted", side_effect=[
                dict(op="retry", value=0), dict(op="abstain", value=0)]):
            self.run_slot()
        self.reopen("abstained")
        first, second = self.journal.records[1:]
        self.assertEqual(first["receipt"]["result"]["status"], "transient")
        self.assertEqual(first["request"]["action"], second["request"]["retry_of"])
        self.assertEqual(first["request"]["payload"], second["request"]["payload"])
        self.assertEqual(self.journal.outcome["observed"]["tokens"], 30)
        self.assertEqual(self.journal.outcome["observed"]["cost"], 4)

    def test_second_transient_closes_without_a_third_charge(self):
        with patch.object(policy, "scripted", return_value=dict(op="retry", value=0)):
            self.run_slot()
        self.reopen("rejected")
        self.assertEqual(self.journal.outcome["observed"]["cost"], 4)


@unittest.skipUnless(importlib.util.find_spec("astropy"), "optional generated FITS")
class ExecutorTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "campaign"
        self.pin = prepare(self.root, 101, adverse=True)
        self.manifest = json.loads((self.root / "manifest.json").read_text())

    def test_requires_fresh_directory_external_pin_and_complete_authorities(self):
        self.assertEqual(len(self.manifest["assignments"]), 18)
        with self.assertRaises(FileExistsError):
            prepare(self.root, 101)
        with self.assertRaises(ValueError):
            execute(self.root, digest("wrong"))
        with self.assertRaises(ValueError):
            execute(self.root, self.pin, mode="verify")
        job = self.manifest["assignments"][-1]
        (self.root / "records" / job["session"]).unlink()
        with self.assertRaises((ValueError, OSError)):
            execute(self.root, self.pin)
        self.assertEqual(list((self.root / "private").iterdir()), [])

    def test_refuses_drift_and_premature_report(self):
        self.manifest["provider"]["settings"]["tier"] = "flex"
        with patch("executor_provider.identity", return_value=self.manifest["provider"]):
            with self.assertRaises(ValueError):
                execute(self.root, self.pin)
        (self.root / "report.json").write_text("{}")
        with self.assertRaises(ValueError):
            execute(self.root, self.pin)
        self.assertEqual(list((self.root / "private").iterdir()), [])

    def test_first_matched_block_and_cancelled_remainder(self):
        cancel = Event()
        claims = set()

        def inspect(stage, job, request):
            if stage == "claimed":
                self.assertNotIn(request["action"], claims)
                claims.add(request["action"])
            if stage == "prepared" and job["index"] == 3:
                cancel.set()

        result = execute(self.root, self.pin, checkpoint=inspect, cancel=cancel)
        report = result["report"]
        self.assertEqual(len(claims), 66)
        self.assertEqual([r["reason"] for r in report["trials"]], [None]*3 + ["cancelled"]*15)
        self.assertEqual([r["observed"]["cost"] for r in report["trials"][:3]], [22]*3)
        self.assertEqual([r["tests"] for r in report["trials"][:3]], [[False, True]]*3)
        with _open(self.root, self.pin, Dependencies()) as (manifest, _, journals):
            for job, journal in zip(manifest["assignments"][:3], journals):
                rows = journal.records
                calls = [r for r in rows if r["request"]["kind"] in ("provider", "retry")]
                self.assertEqual(calls[1]["receipt"]["result"]["status"], "transient")
                self.assertEqual(calls[1]["request"]["payload"], calls[2]["request"]["payload"])
                self.assertEqual(journal.outcome["runtime"] is None, job["arm"] != "C")
                context = calls[-1]["request"]["payload"]
                self.assertEqual("memory" in context, job["arm"] == "C")
                self.assertEqual("stack" in context["operations"], job["arm"] != "A")
                self.assertNotIn("truth", json.dumps(context))
        with patch("subprocess.Popen", side_effect=AssertionError), \
                patch("executor_mission.observe", side_effect=AssertionError):
            for mode in ("resume", "verify"):
                self.assertEqual(execute(self.root, self.pin, mode=mode)["report"], report)
        (self.root / "report.json").write_text("{}")
        with self.assertRaises(ValueError):
            execute(self.root, self.pin, mode="verify")

    def test_same_executor_blocks_stale_shared_and_simulated_host_proofs(self):
        from test_executor_resources import evidence
        proofs = {}
        for job in self.manifest["assignments"]:
            proof = dict(evidence(), session=job["session"], input_sha256=job["input_sha256"],
                         protocol_sha256=self.pin)
            n = job["index"] * 1000
            proof["quota"]["inode"] += n
            for row in proof["boundary"]["mounts"].values():
                row["inode"] += n
            spaces = proof["boundary"]["namespaces"]
            for name in spaces:
                spaces[name] += n
            proofs[job["session"]] = proof
        supplied = dict(proofs=proofs, pins={k: digest(p) for k, p in proofs.items()}, now=101)
        with self.assertRaises(ValueError):
            execute(self.root, self.pin, isolation=dict(supplied, now=161))
        first, second = list(proofs.values())[:2]
        inode = first["quota"]["inode"]
        first["quota"]["inode"] = second["quota"]["inode"]
        supplied["pins"][first["session"]] = digest(first)
        with self.assertRaisesRegex(ValueError, "reuses"):
            execute(self.root, self.pin, isolation=supplied)
        self.assertFalse(list((self.root / "private").iterdir()))
        first["quota"]["inode"] = inode
        supplied["pins"][first["session"]] = digest(first)
        result = execute(self.root, self.pin, isolation=supplied, cancel=lambda: True)
        self.assertEqual(result["preflight"], dict(
            live_ready=False, checked=18, reason="simulated Linux evidence"))
        self.assertFalse(result["report"]["live_ready"])

    def test_recover_unpublished_report_but_reject_removal_after_commit(self):
        from executor import atomic_write
        cancel = Event()
        cancel.set()

        def interrupt(target, value):
            if target.name == "report.json":
                raise LostController
            atomic_write(target, value)

        with patch("executor.atomic_write", side_effect=interrupt):
            with self.assertRaises(LostController):
                execute(self.root, self.pin, cancel=cancel)
        with self.assertRaises(ValueError):
            execute(self.root, self.pin, mode="verify")
        with patch("subprocess.Popen", side_effect=AssertionError):
            execute(self.root, self.pin, mode="resume")
            execute(self.root, self.pin, mode="verify")
            (self.root / "report.json").unlink()
            for mode in ("resume", "verify"):
                with self.assertRaises(ValueError):
                    execute(self.root, self.pin, mode=mode)

    def test_replaceable_turns_and_rollback_through_controller(self):
        import executor_provider as fixture

        class Abstainer:
            __file__ = __file__
            identity = staticmethod(fixture.identity)
            validate = staticmethod(fixture.validate)

            @staticmethod
            def turn(action_id, session, context, *, cancel, **options):
                return fixture.plan(action_id, session, context, dict(op="abstain", value=0),
                                    cancel=cancel)

        root = self.root.parent / "alternative"
        deps = Dependencies(provider=Abstainer)
        pin = prepare(root, 202, deps=deps)
        with self.assertRaises(ValueError):
            execute(root, pin)
        with _open(root, pin, deps) as (_, _, journals):
            first = journals[0]
            initial = first.path.read_bytes()
        report = execute(root, pin, deps=deps)["report"]
        self.assertEqual([r["reason"] for r in report["trials"]], ["abstained"]*18)
        self.assertEqual([r["observed"]["cost"] for r in report["trials"]], [2]*18)
        current = first.path.read_bytes()
        forged = json.loads(current)
        forged["records"][1]["receipt"]["result"]["transport"]["usage"]["input_tokens"] = 1
        with patch("subprocess.Popen", side_effect=AssertionError):
            for replacement in (initial, json.dumps(forged).encode()):
                first.path.write_bytes(replacement)
                first.head.write_bytes(replacement)
                with self.assertRaises(ValueError):
                    execute(root, pin, mode="resume", deps=deps)
            first.path.write_bytes(current)
            first.head.write_bytes(current)
            self.assertEqual(execute(root, pin, mode="verify", deps=deps)["report"], report)
