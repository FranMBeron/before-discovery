"""Exercise the controller's durable gate without a provider or live execution."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from dispatch_ledger import DispatchLedger, LimitError, replay
from ledger import digest


LIMITS = dict(tokens=10, wall_seconds=8, cpu_seconds=4, gpu_seconds=2,
              memory_bytes=40, data_bytes=16, cost=10)
USAGE = dict(input_tokens=3, output_tokens=2, cached_tokens=2, reasoning_tokens=2,
             cpu_seconds=2, gpu_seconds=1, bytes_read=6, bytes_transferred=2,
             memory_bytes=40, cost=5)
REQUEST = ("p1", "provider", {"work": 3}, USAGE, 4)
RESULT = {"reply": "invented"}


class LedgerTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "trial"
        self.args = (self.path, "session", digest("protocol"), LIMITS)
        self.book = DispatchLedger(*self.args)

    def resume(self):
        return DispatchLedger(*self.args, resume=True)

    def attempt(self, request=REQUEST, status="ok"):
        action, _, _, usage, seconds = request
        self.assertTrue(self.book.reserve(*request))
        self.assertTrue(self.book.claim(action))
        receipt = self.book.record(action, RESULT, usage, seconds, status=status)
        self.assertTrue(self.book.settle(receipt))
        return receipt

    def test_retry_reserved_once_only_after_the_first_failed_attempt_was_charged(self):
        first = self.attempt(status="failed")
        retry = self.attempt(("p2", "retry", {"prior": "p1"}, USAGE, 4))
        recovered = self.resume()
        self.assertFalse(recovered.reserve(*REQUEST))
        for receipt in (first, retry):
            self.assertFalse(recovered.claim(receipt["action"]))
            self.assertFalse(recovered.settle(receipt))
        summary = recovered.summary("ok")
        self.assertEqual(summary, replay(*self.args[1:], recovered.records, status="ok"))
        self.assertIsNone(summary["failure_reason"])
        self.assertEqual((summary["retries"], summary["attempts"], summary["failures"]), (1, 2, 1))
        for name in LIMITS:
            self.assertEqual(summary["metrics"][name], LIMITS[name])
        self.assertIsNone(recovered.pending)

    def test_prevent_every_cumulative_overrun_before_admission(self):
        self.attempt()
        for key in list(USAGE) + ["wall_seconds"]:
            if key in ("cached_tokens", "reasoning_tokens"):
                continue
            extra = USAGE.copy()
            if key != "wall_seconds":
                extra[key] += 1
            with self.subTest(key=key), self.assertRaises(LimitError):
                self.book.reserve("t", "tool", {}, extra, 5 if key == "wall_seconds" else 4)
            self.assertIsNone(self.resume().pending)
            self.assertEqual(self.resume().summary()["metrics"]["cost"], 5)

    def test_missing_or_excessive_payment_never_issues_second_dispatch(self):
        self.book.reserve(*REQUEST)
        self.book.claim("p1")
        for missing in ("input_tokens", "output_tokens", "bytes_read", "bytes_transferred",
                        "cpu_seconds", "gpu_seconds", "memory_bytes", "cost", "overrun"):
            with self.subTest(key=missing):
                book = DispatchLedger(self.path.parent / missing, *self.args[1:])
                book.reserve(*REQUEST)
                book.claim("p1")
                usage = dict(USAGE, cost=6) if missing == "overrun" else dict(USAGE, **{missing: None})
                receipt = book.record("p1", RESULT, usage, 4)
                self.assertFalse(book.settle(receipt))
                self.assertTrue(book.pending["claimed"])
                self.assertFalse(book.claim("p1"))
                self.assertIsNotNone(book.summary("ok")["failure_reason"])
                with self.assertRaises(ValueError):
                    book.record("p1", RESULT, USAGE, 4)
                with self.assertRaises(ValueError):
                    book.reserve("p2", "retry", {}, USAGE, 4)
                self.assertEqual(len(book.records), 1)
        self.assertEqual(self.resume().summary("ok")["attempts"], 1)
        self.assertIsNone(self.resume().summary()["metrics"]["tokens"])

    def test_invalid_or_deeply_nested_payload_cannot_poison_recovery(self):
        nested = []
        for _ in range(200):
            nested = [nested]
        for bad in (nested, "\ud800", (1,), float("inf"), {2: "value"}):
            with self.subTest(kind=type(bad)), self.assertRaises(ValueError):
                self.book.reserve("p1", "provider", {"bad": bad}, USAGE, 4)
            self.assertEqual(self.resume().records, [])

    def test_missing_preflight_metric_or_setting_blocks_admission(self):
        for key in ("cost", "bytes_read", "cpu_seconds", "output_tokens"):
            with self.subTest(key=key), self.assertRaises(LimitError):
                self.book.reserve("p1", "provider", {}, dict(USAGE, **{key: None}), 4)
        preview = LIMITS.copy()
        del preview["cost"]
        with self.assertRaises(ValueError):
            DispatchLedger(self.path.parent / "invalid", *self.args[1:3], preview)
        self.assertEqual(self.resume().records, [])

    def test_modified_or_rehashed_receipt_cannot_spend_or_change_outcome(self):
        self.book.reserve(*REQUEST)
        self.book.claim("p1")
        with self.assertRaises(ValueError):
            self.book.settle(dict(action="p1", usage=USAGE, result=RESULT))
        receipt = self.book.record("p1", RESULT, USAGE, 4)
        for changes in (dict(trial="wrong"), dict(action="wrong"), dict(result={"value": 4}),
                        dict(usage=dict(USAGE, cost=1)), dict(protocol_sha256=digest("drift")),
                        dict(seconds=3), dict(request_sha256=digest("other")), dict(status="failed")):
            forged = dict(receipt, **changes)
            del forged["sha256"]
            forged["sha256"] = digest(forged)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.resume().settle(forged)
        self.assertTrue(self.resume().settle(receipt))
        self.assertFalse(self.resume().settle(receipt))

    def test_conflicting_request_or_trial_and_rollback(self):
        self.book.reserve(*REQUEST)
        prepared = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.book.reserve("p1", "tool", {}, USAGE, 4)
        self.book.claim("p1")
        receipt = self.book.record("p1", RESULT, USAGE, 4)
        self.book.settle(receipt)
        for idx, value in ((1, "other"), (2, digest("other")), (3, dict(LIMITS, cost=50))):
            args = list(self.args)
            args[idx] = value
            with self.assertRaises(ValueError):
                DispatchLedger(*args, resume=True)
        self.path.write_bytes(prepared)
        with self.assertRaisesRegex(ValueError, "rollback"):
            self.resume()

    def test_replay_rejects_forged_or_duplicate_events(self):
        self.attempt()
        valid = self.book.records
        for change in (dict(claimed=1), dict(seconds=2), dict(action="other"),
                       dict(receipt=None), dict(payload={}), dict(extra=1)):
            with self.assertRaises(ValueError):
                replay(*self.args[1:], [dict(valid[0], **change)], "ok")
        with self.assertRaises(ValueError):
            replay(*self.args[1:], valid * 2, "ok")
        valid[0]["receipt"]["result"].clear()
        self.assertEqual(self.book.records[0]["receipt"]["result"], RESULT)

    def test_concurrent_claim_attempts_issue_one_authorization(self):
        self.book.reserve(*REQUEST)
        barrier = Barrier(2)

        def attempt(book):
            barrier.wait(timeout=5)
            try:
                return book.claim("p1")
            except ValueError as error:
                self.assertIn("stale", str(error))
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(attempt, [self.book, self.resume()]), [False, True])
        self.assertFalse(self.resume().claim("p1"))
        self.assertEqual(self.resume().pending["action"], "p1")

    def test_crash_between_each_durable_commit_and_projection(self):
        with patch("ledger.atomic_write", side_effect=InterruptedError), self.assertRaises(InterruptedError):
            self.book.reserve(*REQUEST)
        recovered = self.resume()
        self.assertFalse(recovered.reserve(*REQUEST))
        self.assertFalse(recovered.pending["claimed"])
        with patch("ledger.atomic_write", side_effect=InterruptedError), self.assertRaises(InterruptedError):
            recovered.claim("p1")
        recovered = self.resume()
        self.assertFalse(recovered.claim("p1"))
        self.assertIsNone(recovered.pending["receipt"])
        with patch("ledger.atomic_write", side_effect=InterruptedError), self.assertRaises(InterruptedError):
            recovered.record("p1", RESULT, USAGE, 4)
        recovered = self.resume()
        receipt = recovered.pending["receipt"]
        self.assertEqual(receipt, recovered.record("p1", RESULT, USAGE, 4))
        with patch("ledger.atomic_write", side_effect=InterruptedError), self.assertRaises(InterruptedError):
            recovered.settle(receipt)
        recovered = self.resume()
        self.assertFalse(recovered.settle(receipt))
        self.assertFalse(recovered.settle(deepcopy(receipt)))
        self.assertEqual(recovered.summary("ok")["metrics"]["tokens"], 5)
        self.assertEqual(recovered.summary("ok")["attempts"], 1)
