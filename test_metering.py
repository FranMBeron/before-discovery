import unittest
from unittest.mock import Mock

from metering import LimitError, Meter


LIMITS = dict(tokens=10, wall_seconds=6, cpu_seconds=4, gpu_seconds=2,
              memory_bytes=50, data_bytes=16)
DELTA = dict(input_tokens=3, output_tokens=2, cpu_seconds=2, gpu_seconds=1,
             memory_bytes=50, bytes_read=6, bytes_transferred=2, cost=0.5)


class MeterTests(unittest.TestCase):
    def test_exact_caps_peak_memory_and_finish(self):
        meter = Meter(LIMITS)
        work = Mock(return_value=7)
        self.assertEqual(meter.perform("provider", DELTA, 3, work), 7)
        work.assert_called_once_with()
        meter.perform("tool", DELTA, 3, lambda: None)
        summary = meter.finish()
        self.assertIsNone(summary["failure_reason"])
        for name, limit in LIMITS.items():
            self.assertEqual(summary["metrics"][name], limit)
        self.assertIsNone(summary["metrics"]["cached_tokens"])
        self.assertEqual(summary["metrics"]["cost"], 1)
        with self.assertRaises(LimitError):
            meter.perform("retry", DELTA, 0, work)
        work.assert_called_once_with()
        self.assertEqual(meter.finish("failed"), summary)

    def test_each_projected_overrun_stops_before_callback_and_keeps_prior_costs(self):
        for change, duration in ((dict(input_tokens=4), 3), (dict(output_tokens=3), 3),
                                 (dict(cpu_seconds=3), 3), (dict(gpu_seconds=2), 3),
                                 (dict(memory_bytes=51), 3), (dict(bytes_read=7), 3),
                                 (dict(bytes_transferred=3), 3), ({}, 4)):
            with self.subTest(change=change, duration=duration):
                meter = Meter(LIMITS)
                meter.perform("provider", DELTA, 3, lambda: None)
                work = Mock()
                with self.assertRaises(LimitError):
                    meter.perform("tool", dict(DELTA, **change), duration, work)
                with self.assertRaises(LimitError):
                    meter.perform("tool", DELTA, 1, work)
                work.assert_not_called()
                summary = meter.finish("ok")
                self.assertEqual(summary["failure_reason"], "budget_exhausted")
                self.assertEqual(summary["metrics"]["wall_seconds"], 3)
                self.assertEqual(summary["metrics"]["tokens"], 5)
                self.assertEqual(summary["attempts"], 1)

    def test_invalid_or_missing_projection_cannot_invoke_work_or_reopen(self):
        for usage, duration in ((None, 1), ({}, 1), (dict(DELTA, gpu_seconds=None), 1),
                                (dict(DELTA, input_tokens=True), 1), (DELTA, None),
                                (DELTA, True), (DELTA, -1)):
            with self.subTest(usage=usage, duration=duration):
                meter = Meter(LIMITS)
                work = Mock()
                with self.assertRaises(LimitError):
                    meter.perform("provider", usage, duration, work)
                with self.assertRaises(LimitError):
                    meter.perform("provider", DELTA, 1, work)
                work.assert_not_called()
                self.assertEqual(meter.finish()["failure_reason"], "rejected")

    def test_non_callable_operation_is_rejected_before_charging(self):
        meter = Meter(LIMITS)
        meter.perform("provider", DELTA, 3, lambda: 1)
        with self.assertRaises(LimitError):
            meter.perform("tool", DELTA, 3, None)
        summary = meter.finish()
        self.assertEqual(summary["failure_reason"], "rejected")
        self.assertEqual(summary["attempts"], 1)
        self.assertEqual(summary["metrics"]["cost"], DELTA["cost"])
        self.assertEqual(summary["metrics"]["wall_seconds"], 3)

    def test_worker_failure_is_charged_once_and_can_be_retried(self):
        meter = Meter(LIMITS)
        usage = DELTA.copy()
        error = RuntimeError("invented failure")

        def fail():
            usage.clear()
            raise error

        with self.assertRaises(RuntimeError) as caught:
            meter.perform("provider", usage, 3, fail)
        self.assertIs(caught.exception, error)
        self.assertEqual(meter.perform("retry", DELTA, 3, lambda: 9), 9)
        summary = meter.finish()
        self.assertEqual(summary["failures"], 1)
        self.assertEqual(summary["retries"], 1)
        self.assertEqual(summary["metrics"]["tokens"], 10)
        self.assertEqual(summary["metrics"]["wall_seconds"], 6)
        self.assertEqual(summary["metrics"]["cost"], 1)
        self.assertIsNone(summary["failure_reason"])

    def test_nested_work_cannot_reuse_the_same_budget(self):
        meter = Meter(LIMITS)
        nested = Mock()
        with self.assertRaises(RuntimeError):
            meter.perform("tool", DELTA, 3, lambda: meter.perform("tool", DELTA, 4, nested))
        nested.assert_not_called()
        summary = meter.finish("crash")
        self.assertEqual(summary["failures"], 1)
        self.assertEqual(summary["failure_reason"], "crash")
