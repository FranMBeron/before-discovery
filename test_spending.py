"""A seven-ceiling contract meters money even on failed and retried work."""
import unittest
from unittest.mock import Mock

from metering import LimitError, Meter
from observer import Observer


LIMITS = dict(tokens=10, cpu_seconds=10, wall_seconds=10, gpu_seconds=0,
              data_bytes=50, memory_bytes=32, cost=6)
DELTA = dict(input_tokens=3, output_tokens=2, cached_tokens=3, reasoning_tokens=2,
             cpu_seconds=1, gpu_seconds=0, bytes_read=12, bytes_transferred=13,
             memory_bytes=32, cost=3)


class SpendingTests(unittest.TestCase):
    def test_money_is_required_for_verified_completion_under_a_spending_limit(self):
        for cost, missing, exceeded in ((3, [], []), (4, [], ["cost"]), (None, ["cost"], [])):
            with self.subTest(cost=cost):
                observer = Observer(LIMITS)
                observer.record("provider", 1, status="failed", usage=DELTA)
                observer.record("retry", 2, usage=dict(DELTA, cost=cost))
                observer.record("finish", 2)
                summary = observer.summary()
                self.assertEqual(summary["missing"], missing)
                self.assertEqual(summary["exceeded"], exceeded)
                self.assertEqual(summary["within_limits"], cost == 3)
                self.assertEqual(summary["metrics"]["tokens"], 10)
                self.assertEqual(summary["metrics"]["memory_bytes"], 32)
                self.assertEqual(summary["metrics"]["data_bytes"], 50)
                self.assertEqual(summary["retries"], 1)

    def test_zero_money_cap_excludes_spending_before_callback(self):
        callback = Mock()
        meter = Meter(dict(LIMITS, cost=0))
        meter.perform("tool", dict(DELTA, cost=0), 1, callback)
        with self.assertRaises(LimitError):
            meter.perform("provider", DELTA, 1, callback)
        self.assertEqual(meter.finish()["failure_reason"], "budget_exhausted")
        callback.assert_called_once()

    def test_coding_operation_is_a_metered_attempt(self):
        observer = Observer(LIMITS)
        observer.record("coding", 2, usage=DELTA)
        observer.record("finish", 2)
        self.assertEqual(observer.summary()["attempts"], 1)
        self.assertIsNone(observer.summary()["failure_reason"])

    def test_unreported_worker_outcome_counts_attempt_but_cannot_earn_credit(self):
        observer = Observer(LIMITS)
        observer.record("process", 2, status="crash", usage={"cpu_seconds": 1})
        observer.record("finish", 2, status="crash")
        summary = observer.summary()
        self.assertEqual(summary["attempts"], 1)
        self.assertEqual(summary["failure_reason"], "crash")
        self.assertIsNone(summary["metrics"]["tokens"])
        self.assertIn("cost", summary["missing"])
