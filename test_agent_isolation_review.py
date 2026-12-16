"""Independent adversarial tests on the generated coding campaign only."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from controller import _stage
from ledger import digest
from offline_campaign import Fixture, LIMITS
from offline_process import Channel, Meter, encode


class SlotReviewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.fixture = Fixture(123, 4, digest("fixture"))
        _, self.probes, _ = self.fixture.prepare(self.root)
        self.job, self.other, *_ = self.fixture.spec["assignments"]
        self.slot = self.root / "slots" / self.job["workspace"]

    def deny_before_worker(self):
        # A bad binding can fail at the freeze boundary or be recorded as a
        # rejected trial. In either case the worker must never be dispatched.
        with patch("offline_process.subprocess.Popen", side_effect=OSError) as spawn:
            try:
                self.fixture.run_slot(self.job, self.probes, self.root)
            except ValueError:
                pass
            spawn.assert_not_called()

    def test_changed_input_does_not_reach_worker(self):
        self.fixture.scene["frames"][1]["pixels"][3][3] += 1
        self.deny_before_worker()

    def test_other_trial_session_cannot_replace_frozen_session(self):
        slots = self.probes["slots"]
        slots[self.job["workspace"]]["session"] = slots[self.other["workspace"]]["session"]
        self.deny_before_worker()

    def test_existing_code_symlink_must_never_receive_files(self):
        # This destination is disposable and outside every participant slot.
        outside = self.root / "invented"
        outside.mkdir()
        (self.slot / "code").symlink_to(outside)
        self.deny_before_worker()
        self.assertEqual(list(outside.iterdir()), [])

    def test_hidden_fields_in_worker_request_are_rejected_before_staging(self):
        request = self.fixture.request

        def leaking(*args):
            return dict(request(*args), labels={"dx": 4})

        with patch.object(self.fixture, "request", leaking):
            self.deny_before_worker()

    def test_global_brief_drift_must_not_change_one_arm(self):
        with patch("offline_campaign.BRIEF", "different instructions for one slot"):
            self.deny_before_worker()

    def test_newly_writable_allocation_parent_blocks_staging(self):
        parent = self.slot.parent
        parent.chmod(0o777)
        try:
            self.deny_before_worker()
        finally:
            parent.chmod(0o700)

    def test_cannot_retry_a_different_prompt(self):
        # A worker changes its next intent after a known transient failure.
        # The boundary must reject this before granting a charged retry.
        grant = Channel.grant
        attempted = []

        def altered(channel, action, **options):
            attempted.append(action)
            if len(attempted) > 1:
                raise ValueError("unearned retry")
            receipt = grant(channel, action, **options)
            self.assertEqual(receipt[1], "failed")
            channel.intent["payload"]["prompt"]["brief"] = "another prompt"
            return receipt

        with patch.object(Channel, "grant", altered):
            row = self.fixture.run_slot(self.job, self.probes, self.root, "retry")
        self.assertEqual(len(attempted), 1)
        self.assertEqual(row["status"], "rejected")

    def test_private_checkpoint_head_cannot_disagree_with_completed_projection(self):
        original = Channel.close
        job = next(j for j in self.fixture.spec["assignments"] if j["arm"] == "C")
        slot = self.root / "slots" / job["workspace"]

        def break_head(channel, **kwargs):
            original(channel, **kwargs)
            if kwargs.get("complete"):
                head = slot / "scratch" / "state-0.json.ledger"
                self.assertTrue(head.is_file())
                head.write_text("{}")

        with patch.object(Channel, "close", break_head):
            row = self.fixture.run_slot(job, self.probes, self.root)
        self.assertEqual(row["status"], "rejected")

    def test_child_already_exited_when_group_signal_reports_permission_error(self):
        # Darwin can report EPERM when the process exited just before the
        # killpg. Regardless of disposition, always close pipes and reap.
        root = self.root / "disposable"
        root.mkdir()
        greeting = dict(intent={"kind": "provider", "payload": {}}, cpu=0.001, peak=1024)
        worker = f"print({encode(greeting).decode()!r}, flush=True)\n"
        _stage(root, {"agent_worker.py": worker.encode()})
        channel = Channel(root, {"fixture": True}, 0, Meter(LIMITS))
        child = channel.process
        try:
            self.assertEqual(child.stdout.read(1), b"")
            with patch("controller.os.killpg", side_effect=PermissionError(1, "already exited")):
                try:
                    channel.close()
                except PermissionError:
                    pass
            self.assertIsNotNone(child.returncode)
            self.assertTrue(child.stdin.closed)
            self.assertTrue(child.stdout.closed)
        finally:
            child.wait(timeout=5)
            child.stdout.close()
            child.stdin.close()

    def test_post_freeze_source_and_cap_drift_both_block_the_slot(self):
        for key in ("source", "limits"):
            with self.subTest(field=key):
                if key == "source":
                    with patch.dict(self.fixture.image, {"agent_double.py": b"changed"}):
                        self.deny_before_worker()
                else:
                    with patch.dict(self.fixture.spec["limits"], {"tokens": 1024}):
                        self.deny_before_worker()

    def test_post_submission_contamination_preserves_all_charges(self):
        close = Channel.close

        def contaminate(channel, **kwargs):
            close(channel, **kwargs)
            if kwargs.get("complete"):
                (self.slot / "cache" / "foreign").touch()

        with patch.object(Channel, "close", contaminate):
            row = self.fixture.run_slot(self.job, self.probes, self.root)
        self.assertEqual(row["status"], "rejected")
        self.assertEqual(sum(r["receipt"]["usage"]["cost"] for r in row["records"]), 12)

    def test_invalid_terminal_evidence_is_a_charged_failure(self):
        grant = Channel.grant

        def altered(channel, action, **options):
            packet = grant(channel, action, **options)
            if channel.intent.get("status") == "ok":
                channel.intent["report"]["value"] ^= 1
            return packet

        with patch.object(Channel, "grant", altered):
            row = self.fixture.run_slot(self.job, self.probes, self.root)
        self.assertEqual(row["status"], "rejected")
        self.assertEqual(sum(record["receipt"]["usage"]["cost"] for record in row["records"]), 12)
