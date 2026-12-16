from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

from harness.budget import ActionId
from harness.checkpoint import TrialStore
from ledger import atomic_write, digest


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "trial.json"
        self.args = (self.path, "t", "a" * 64, "b" * 64, 10)
        self.store = TrialStore.create(*self.args)
        self.first = ActionId("t", "step-1")
        self.second = ActionId("t", "step-2")
        self.proposal = {"tool": "count", "parameters": {"index": 1}}
        self.receipt = {"status": "ok", "evidence": ["sample"], "memory": {"count": 1}}

    def resume(self):
        return TrialStore.resume(*self.args)

    def test_interrupted_dispatch_stays_reserved_until_reconciled(self):
        self.assertTrue(self.store.reserve(self.first, 6, self.proposal))
        recovered = self.resume()
        self.assertFalse(recovered.reserve(self.first, 6, self.proposal))
        self.assertEqual(recovered.records, [
            dict(key="step-1", tokens=6, proposal=self.proposal, used=None, receipt=None)])
        for used in (None, 7, -1, 0.5, True):
            with self.subTest(used=used), self.assertRaises(ValueError):
                recovered.close(self.first, used, self.receipt)
        cyclic = {}
        cyclic["cycle"] = cyclic
        for invalid in (None, {}, [], {"usage": float("nan")}, {"x": (1,)}, {0: "x"},
                        {"x": "\ud800"}, cyclic):
            with self.subTest(payload=invalid), self.assertRaises(ValueError):
                recovered.close(self.first, 1, invalid)
        recovered = self.resume()
        with self.assertRaises(ValueError):
            recovered.reserve(self.second, 1, self.proposal)
        self.assertEqual((recovered.reserved, recovered.spent, recovered.remaining), (6, 0, 4))
        failure = {"status": "failed", "reason": "timeout"}
        self.assertTrue(recovered.close(self.first, 4, failure))
        restarted = self.resume()
        self.assertFalse(restarted.close(self.first, 4, failure))
        self.assertFalse(restarted.reserve(self.first, 6, self.proposal))
        self.assertEqual((restarted.reserved, restarted.spent, restarted.remaining), (0, 4, 6))
        with self.assertRaises(ValueError):
            restarted.reserve(self.second, 7, self.proposal)
        self.assertTrue(restarted.reserve(self.second, 6, self.proposal))
        self.assertTrue(restarted.close(self.second, 0, self.receipt))
        self.assertEqual(self.resume().spent, 4)

    def test_bound_payloads_and_conflicting_retries(self):
        expected = deepcopy(self.proposal), deepcopy(self.receipt)
        self.store.reserve(self.first, 6, self.proposal)
        self.proposal["parameters"]["index"] = True
        self.store.close(self.first, 1, self.receipt)
        self.receipt["memory"]["count"] = 1.0
        self.store.records[0]["receipt"]["evidence"].clear()
        for store in (self.store, self.resume()):
            row = store.records[0]
            self.assertEqual((row["proposal"], row["receipt"]), expected)
            with self.assertRaises(ValueError):
                store.reserve(self.first, 6, self.proposal)
            with self.assertRaises(ValueError):
                store.reserve(self.first, 5, expected[0])
            with self.assertRaises(ValueError):
                store.close(self.first, 1, self.receipt)
            with self.assertRaises(ValueError):
                store.close(self.first, 2, expected[1])
            with self.assertRaises(ValueError):
                store.reserve(ActionId("other", "step-1"), 6, expected[0])
            self.assertEqual(store.spent, 1)

    def test_refuses_overwrite_missing_resume_and_changed_bindings(self):
        self.store.reserve(self.first, 4, self.proposal)
        with self.assertRaises(FileExistsError):
            TrialStore.create(*self.args)
        with self.assertRaises(FileNotFoundError):
            TrialStore.resume(self.path.with_suffix(".missing"), *self.args[1:])
        for index, bad in ((1, "another"), (2, "c" * 64), (3, "d" * 64),
                           (4, 11), (4, 10.0), (2, "g" * 64), (3, "b" * 63)):
            args = list(self.args)
            args[index] = bad
            with self.subTest(index=index, bad=bad), self.assertRaises(ValueError):
                TrialStore.resume(*args)
        self.assertEqual(self.resume().reserved, 4)

    def test_placeholder_digests_never_create_a_checkpoint(self):
        for index in (2, 3):
            args = list(self.args)
            args[0] = self.path.with_suffix(".missing")
            args[index] = "0" * 64
            with self.subTest(index=index), self.assertRaises(ValueError):
                TrialStore.create(*args)
            self.assertFalse(args[0].exists())

    def test_bounded_nesting_remains_replayable_and_reconcilable(self):
        value = "sample"
        for _ in range(63):
            value = [value]
        safe = {"value": value}
        unsafe = {"nested": safe}
        with self.assertRaises(ValueError):
            self.store.reserve(self.first, 4, unsafe)
        self.assertEqual(self.resume().records, [])
        self.assertTrue(self.store.reserve(self.first, 4, safe))
        with self.assertRaises(ValueError):
            self.resume().close(self.first, 2, unsafe)
        self.assertEqual(self.resume().reserved, 4)
        self.assertTrue(self.resume().close(self.first, 2, safe))
        self.assertEqual(self.resume().records[0]["receipt"], safe)

        body = json.loads(self.path.read_text())
        del body["sha256"]
        body["records"][0]["proposal"] = unsafe
        self.path.write_text(json.dumps(dict(body, sha256=digest(body))))
        with self.assertRaises(ValueError):
            self.resume()

    def test_corruption_blocks_resume_and_existing_writer(self):
        self.store.reserve(self.first, 6, self.proposal)
        raw = self.path.read_text()
        for damaged in (raw[:-4], "[" * 2048 + "]" * 2048, raw.replace('"count"', '"sum"'),
                        raw.replace('"schema": 1', '"schema": 1, "schema": 1')):
            self.path.write_text(damaged)
            with self.assertRaises(ValueError):
                self.resume()
            with self.assertRaises(ValueError):
                self.store.close(self.first, 1, self.receipt)
            self.assertEqual(self.path.read_text(), damaged)

    def test_replay_rejects_inconsistent_records_even_with_valid_checksum(self):
        self.store.reserve(self.first, 6, self.proposal)
        body = json.loads(self.path.read_text())
        del body["sha256"]
        row = body["records"][0]
        for changes in (dict(schema=True), dict(extra=0), dict(records=[row, row]),
                        dict(records=[row, dict(row, key="other", tokens=1)]),
                        dict(records=[dict(row, used=0)]),
                        dict(records=[dict(row, used=7, receipt=self.receipt)]),
                        dict(records=[dict(row, receipt=self.receipt)]),
                        dict(records=[dict(row, tokens=11)])):
            changed = dict(body, **changes)
            self.path.write_text(json.dumps(dict(changed, sha256=digest(changed))))
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.resume()

    def test_failed_replace_never_publishes_uncommitted_state(self):
        with patch("ledger.os.replace", side_effect=OSError), self.assertRaises(OSError):
            self.store.reserve(self.first, 6, self.proposal)
        self.assertEqual(self.store.records, [])
        self.assertEqual(self.resume().records, [])
        self.assertTrue(self.store.reserve(self.first, 6, self.proposal))
        with patch("ledger.os.replace", side_effect=OSError), self.assertRaises(OSError):
            self.store.close(self.first, 2, self.receipt)
        self.assertEqual(self.store.reserved, 6)
        self.assertEqual(self.resume().reserved, 6)
        self.assertTrue(self.store.close(self.first, 2, self.receipt))

    def test_interruption_after_replace_never_reopens_or_double_charges(self):
        def write_then_interrupt(path, value):
            atomic_write(path, value)
            raise InterruptedError

        with patch("harness.checkpoint.atomic_write", side_effect=write_then_interrupt):
            with self.assertRaises(InterruptedError):
                self.store.reserve(self.first, 6, self.proposal)
            with self.assertRaisesRegex(ValueError, "stale"):
                self.store.reserve(self.first, 6, self.proposal)
            recovered = self.resume()
            self.assertFalse(recovered.reserve(self.first, 6, self.proposal))
            with self.assertRaises(InterruptedError):
                recovered.close(self.first, 2, self.receipt)
        recovered = self.resume()
        self.assertFalse(recovered.close(self.first, 2, self.receipt))
        self.assertEqual((recovered.spent, recovered.remaining), (2, 8))

    def test_concurrent_writers_cannot_both_authorize_dispatch(self):
        barrier = Barrier(2)

        def attempt(store):
            barrier.wait(timeout=5)
            try:
                return store.reserve(self.first, 6, self.proposal)
            except ValueError as error:
                self.assertIn("stale", str(error))
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(attempt, (self.store, self.resume())))
        self.assertCountEqual(outcomes, (True, False))
        self.assertEqual(self.resume().reserved, 6)
