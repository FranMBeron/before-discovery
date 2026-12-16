"""Durability, single grant and rollback checks for the controller journal."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from executor_recovery import Journal
from ledger import atomic_write, digest


BINDING = {"session": "synthetic-slot-1", "protocol_sha256": digest("frozen")}
REQUEST = dict(action="turn-0", kind="provider", payload={"allowance": 25})
RECEIPT = dict(action="turn-0", tokens=15, cost=2, result={"op": "continue"})
OUTCOME = dict(status="ok", known_tokens=15)


class JournalTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / "slot.json"
        self.journal = Journal(self.path, BINDING, create=True)

    def reopen(self):
        return Journal(self.path, BINDING)

    def test_single_authorization_across_reopens_and_duplicate_settlement(self):
        self.assertTrue(self.journal.prepare(REQUEST))
        self.assertFalse(self.reopen().prepare(REQUEST))
        self.assertTrue(self.reopen().claim())
        for _ in range(2):
            j = self.reopen()
            self.assertFalse(j.claim())
            self.assertFalse(j.prepare(REQUEST))
            self.assertRaises(ValueError, j.prepare, dict(REQUEST, action="turn-1"))
            self.assertRaises(ValueError, j.settle)
        self.assertTrue(self.reopen().record(RECEIPT))
        self.assertTrue(self.reopen().settle())
        for _ in range(2):
            j = self.reopen()
            self.assertFalse(j.claim())
            self.assertFalse(j.record(RECEIPT))
            self.assertFalse(j.settle())
            self.assertRaises(ValueError, j.record, dict(RECEIPT, tokens=14))
            self.assertEqual(sum(row["receipt"]["cost"] for row in j.records), 2)
        self.assertTrue(self.reopen().prepare(dict(REQUEST, action="turn-1")))
        self.assertTrue(self.reopen().claim())
        self.assertRaises(ValueError, self.reopen().record, RECEIPT)

    def test_prior_snapshot_cannot_restore_a_grant_or_reverse_settlement(self):
        j = self.journal
        j.prepare(REQUEST)
        for advance in (j.claim, lambda: j.record(RECEIPT), j.settle, lambda: j.seal(OUTCOME)):
            prior = j.path.read_bytes()
            advance()
            current = j.path.read_bytes()
            for files in ((j.path,), (j.head,), (j.path, j.head)):
                for path in files:
                    path.write_bytes(prior)
                with self.assertRaisesRegex(ValueError, "rollback"):
                    self.reopen()
                for path in files:
                    path.write_bytes(current)
                self.reopen()

    def test_coordinated_receipt_edit_and_missing_or_aliased_artifacts(self):
        j = self.journal
        j.prepare(REQUEST)
        j.claim()
        j.record(RECEIPT)
        state = json.loads(j.path.read_bytes())
        state["records"][-1]["receipt"]["tokens"] = 0
        original = j.path.read_bytes()
        atomic_write(j.head, state)
        atomic_write(j.path, state)
        self.assertRaises(ValueError, j.settle)
        self.assertRaises(ValueError, self.reopen)
        j.path.write_bytes(original)
        j.head.write_bytes(original)
        for path in (j.path, j.head, j.anchor):
            tmp = path.with_suffix(".saved")
            path.rename(tmp)
            self.assertRaises(FileNotFoundError, self.reopen)
            self.assertRaises(FileExistsError, Journal, j.path, BINDING, create=True)
            path.symlink_to(tmp)
            self.assertRaises(ValueError, self.reopen)
            path.unlink()
            os.link(tmp, path)
            self.assertRaises(ValueError, self.reopen)
            path.unlink()
            tmp.rename(path)
        self.assertTrue(j.settle())

    def test_protocol_binding_stale_writer_and_detached_snapshots(self):
        self.assertRaises(ValueError, Journal, self.path, dict(BINDING, session="another"))
        stale = self.reopen()
        supplied = dict(REQUEST)
        self.journal.prepare(supplied)
        supplied["kind"] = "changed"
        self.journal.records[-1]["stage"] = "settled"
        self.assertEqual(self.journal.records[-1]["request"], REQUEST)
        self.assertEqual(self.journal.records[-1]["stage"], "prepared")
        with self.assertRaisesRegex(ValueError, "stale"):
            stale.prepare(REQUEST)
        a, b = self.reopen(), self.reopen()
        self.assertTrue(a.claim())
        self.assertRaises(ValueError, b.claim)
        self.assertFalse(self.reopen().claim())

    def test_matching_checksums_cannot_legitimize_an_invalid_transition(self):
        j = self.journal
        j.prepare(REQUEST)
        j.claim()
        j.record(RECEIPT)
        j.settle()
        row = j.records[0]
        state = json.loads(j.path.read_bytes())
        for records in ([row, row], [dict(row, stage="unknown")],
                        [dict(row, receipt=None)], [dict(row, stage="prepared")],
                        [dict(row, receipt=dict(RECEIPT, action="another"))]):
            changed = dict(state, records=records)
            pin = dict(current=digest(changed), target=None)
            atomic_write(j.anchor, dict(pin, sha256=digest(pin)))
            atomic_write(j.head, changed)
            atomic_write(j.path, changed)
            self.assertRaises(ValueError, self.reopen)

    def test_unknown_receipt_can_be_preserved_but_never_reissued_after_seal(self):
        j = self.journal
        j.prepare(REQUEST)
        j.claim()
        j.record(dict(RECEIPT, tokens=None, cost=None))
        pending = {"status": "interrupted"}
        self.assertTrue(j.seal(pending))
        j.outcome.clear()
        for _ in range(2):
            j = self.reopen()
            self.assertEqual(j.outcome, pending)
            self.assertEqual(j.records[-1]["stage"], "recorded")
            self.assertIsNone(j.records[-1]["receipt"]["cost"])
            self.assertFalse(j.seal(pending))
            self.assertRaises(ValueError, j.seal, OUTCOME)
            self.assertRaises(ValueError, j.claim)
            self.assertRaises(ValueError, j.record, RECEIPT)
            self.assertRaises(ValueError, j.settle)
            self.assertRaises(ValueError, j.prepare, dict(REQUEST, action="turn-1"))

    def test_invalid_order_and_non_json_never_change_state(self):
        j = self.journal
        self.assertRaises(ValueError, j.claim)
        self.assertRaises(ValueError, j.record, RECEIPT)
        self.assertRaises(ValueError, j.settle)
        for item in ({}, dict(REQUEST, action=1), dict(REQUEST, kind=" "),
                     dict(REQUEST, payload={"x": (1, 2)}), dict(REQUEST, cost=float("nan"))):
            self.assertRaises(ValueError, j.prepare, item)
        self.assertEqual(self.reopen().records, [])
        j.prepare(REQUEST)
        self.assertRaises(ValueError, j.prepare, dict(REQUEST, kind="tool"))
        self.assertRaises(ValueError, j.record, RECEIPT)
        self.assertRaises(ValueError, j.settle)
        j.claim()
        self.assertRaises(ValueError, j.record, dict(RECEIPT, cost=float("inf")))
        self.assertEqual(self.reopen().records[-1]["stage"], "claimed")

    def test_every_interrupted_rename_recovers_only_the_committed_transition(self):
        # Simulate lost acknowledgement after each of four atomic renames.
        steps = (("prepare", (REQUEST,)), ("claim", ()), ("record", (RECEIPT,)),
                 ("settle", ()), ("seal", (OUTCOME,)))
        for step, (name, args) in enumerate(steps):
            for interruption in range(1, 5):
                with self.subTest(operation=name, rename=interruption):
                    path = self.path.with_name(f"{step}-{interruption}.json")
                    j = Journal(path, BINDING, create=True)
                    for previous, parameters in steps[:step]:
                        getattr(j, previous)(*parameters)
                    before = (j.records, j.outcome)
                    writes = []

                    def interrupt(target, data):
                        atomic_write(target, data)
                        writes.append(target)
                        if len(writes) == interruption:
                            raise InterruptedError

                    with patch("executor_recovery.atomic_write", interrupt):
                        self.assertRaises(InterruptedError, getattr(j, name), *args)
                    restored = Journal(path, BINDING)
                    if interruption == 1:
                        self.assertEqual((restored.records, restored.outcome), before)
                        self.assertTrue(getattr(restored, name)(*args))
                    for _ in range(2):
                        recovered = Journal(path, BINDING)
                        self.assertFalse(getattr(recovered, name)(*args))
                        self.assertEqual(recovered.records, restored.records)
                        self.assertEqual(recovered.outcome, restored.outcome)

    def test_process_exit_during_receipt_publication_recovers_without_second_grant(self):
        # The isolated child imports only committed controller code and
        # synthetic constants. No participant content is interpreted.
        worker = """
import os, sys
sys.path.insert(0, '.')
import executor_recovery as recovery
from test_executor_recovery import BINDING, REQUEST, RECEIPT
j = recovery.Journal(sys.argv[1], BINDING)
j.prepare(REQUEST)
if not j.claim():
    raise RuntimeError('unexpected duplicate claim')
publish = recovery.atomic_write
def crash(path, state):
    publish(path, state)
    if path == j.head:
        os._exit(75)
recovery.atomic_write = crash
j.record(RECEIPT)
"""
        result = subprocess.run([sys.executable, "-I", "-B", "-S", "-c", worker, self.path],
                                cwd=Path(__file__).parent, timeout=10, env={"HOME": str(self.path.parent)})
        self.assertEqual(result.returncode, 75)
        j = self.reopen()
        self.assertEqual(j.records, [dict(request=REQUEST, receipt=RECEIPT, stage="recorded")])
        self.assertFalse(j.claim())
        self.assertTrue(j.settle())
        for _ in range(2):
            j = self.reopen()
            self.assertFalse(j.claim())
            self.assertFalse(j.settle())
