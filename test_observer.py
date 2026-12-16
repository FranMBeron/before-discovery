import math
import unittest

from observer import Observer


LIMITS = dict(tokens=30, wall_seconds=10, cpu_seconds=8, gpu_seconds=0,
              memory_bytes=100, data_bytes=50)
USAGE = dict(input_tokens=2, output_tokens=3, cached_tokens=2, reasoning_tokens=1,
             cpu_seconds=1, gpu_seconds=0, memory_bytes=80, bytes_read=5,
             bytes_transferred=2, cost=0.5)


class ObserverTests(unittest.TestCase):
    def test_neutral_accounting_includes_failed_work_and_retry(self):
        observer = Observer(LIMITS)
        for index, kind in enumerate(("setup", "planning", "provider", "retry",
                                      "tool", "orchestration")):
            measured = dict(USAGE, memory_bytes=100 if index == 1 else 80)
            observer.record(kind, index, usage=measured,
                            status="failed" if kind == "provider" else "ok")
        observer.record("incident", 8)
        observer.record("intervention", 9, assistance=False)
        observer.record("finish", 10)
        summary = observer.summary()
        self.assertTrue(summary["within_limits"])
        self.assertIsNone(summary["failure_reason"])
        self.assertEqual(summary["metrics"], dict(
            input_tokens=12, output_tokens=18, cached_tokens=12, reasoning_tokens=6,
            tokens=30, cpu_seconds=6, gpu_seconds=0, memory_bytes=100, bytes_read=30,
            bytes_transferred=12, data_bytes=42, wall_seconds=10, cost=3))
        self.assertEqual(summary["attempts"], 3)
        for key in ("retries", "failures", "interventions", "incidents"):
            self.assertEqual(summary[key], 1)

    def test_unknown_usage_is_sticky_even_after_recovery(self):
        for name, limit in (("input_tokens", "tokens"), ("output_tokens", "tokens"),
                            ("cpu_seconds", "cpu_seconds"), ("gpu_seconds", "gpu_seconds"),
                            ("memory_bytes", "memory_bytes"), ("bytes_read", "data_bytes"),
                            ("bytes_transferred", "data_bytes")):
            with self.subTest(name=name):
                observer = Observer(LIMITS)
                partial = USAGE.copy()
                del partial[name]
                observer.record("tool", 1, usage=partial, status="failed")
                observer.record("retry", 2, usage=USAGE)
                observer.record("finish", 3)
                summary = observer.summary()
                self.assertIsNone(summary["metrics"][limit])
                self.assertEqual(summary["missing"], [limit])
                self.assertEqual(summary["failure_reason"], "unverified_limit")

    def test_no_work_unknown_optional_metrics_and_assistance(self):
        observer = Observer(LIMITS)
        self.assertIsNone(observer.summary()["metrics"]["wall_seconds"])
        self.assertEqual(observer.summary()["failure_reason"], "incomplete")
        observer.record("provider", 1, usage=dict(USAGE, cost=None, cached_tokens=None))
        observer.record("intervention", 2)
        observer.record("finish", 3)
        summary = observer.summary()
        self.assertTrue(summary["within_limits"])
        self.assertIsNone(summary["metrics"]["cost"])
        self.assertIsNone(summary["metrics"]["cached_tokens"])
        self.assertEqual(summary["failure_reason"], "assisted")
        observer = Observer(LIMITS)
        observer.record("finish", 0)
        self.assertFalse(observer.summary()["within_limits"])

    def test_unmetered_attempt_cannot_disappear_from_the_totals(self):
        observer = Observer(LIMITS)
        observer.record("provider", 1, status="failed")
        observer.record("retry", 2, usage=USAGE)
        observer.record("finish", 3)
        self.assertEqual(set(observer.summary()["missing"]), set(LIMITS) - {"wall_seconds"})
        self.assertIsNone(observer.summary()["metrics"]["cost"])

    def test_finish_requires_a_successful_attempt_even_when_usage_is_known(self):
        for kind, status in (("finish", "ok"), ("setup", "ok"), ("planning", "ok"),
                             ("provider", "failed"), ("tool", "timeout")):
            with self.subTest(kind=kind, status=status):
                observer = Observer(LIMITS)
                observer.record(kind, 1, usage=USAGE, status=status)
                if kind != "finish":
                    observer.record("finish", 2)
                self.assertTrue(observer.summary()["within_limits"])
                self.assertEqual(observer.summary()["failure_reason"], "no_successful_attempt")
        observer = Observer(LIMITS)
        observer.record("provider", 1, status="failed", usage=USAGE)
        observer.record("retry", 2, usage=USAGE)
        observer.record("finish", 3)
        self.assertIsNone(observer.summary()["failure_reason"])

    def test_validate_limits_events_and_isolate_snapshots(self):
        for limits in ({}, dict(LIMITS, arm="A"), dict(LIMITS, cpu_seconds=True),
                       dict(LIMITS, tokens=0), dict(LIMITS, wall_seconds=math.nan)):
            with self.assertRaises(ValueError):
                Observer(limits)
        limits, usage = LIMITS.copy(), USAGE.copy()
        observer = Observer(limits)
        observer.record("provider", 1.5, usage=usage)
        with self.assertRaises(ValueError):
            observer.record("finish", 2, status=[])
        usage["output_tokens"] = 100
        limits["tokens"] = 1
        snapshot = observer.summary()
        snapshot["events"][0]["usage"]["input_tokens"] = 50
        self.assertEqual(observer.summary()["metrics"]["tokens"], 5)
        self.assertEqual(observer.summary()["limits"], LIMITS)
        for kind, elapsed, measured in (
            ("finish", 1, None), ("provider", math.inf, {}), ("arm", 3, {}),
            ("setup", 2, {"arm": "A"}), ("tool", 2, {"memory_bytes": 1.5}),
            ("setup", 2, {"cost": -1}), ("tool", 2, {"gpu_seconds": True}),
            ("provider", 2, dict(USAGE, reasoning_tokens=5)),
        ):
            with self.assertRaises(ValueError):
                observer.record(kind, elapsed, usage=measured)
        observer.record("finish", 2)
        with self.assertRaises(ValueError):
            observer.record("finish", 3)
        self.assertEqual(len(observer.events), 2)

    def test_every_limit_is_checked(self):
        observer = Observer(LIMITS)
        observer.record("provider", 10, usage=dict(
            USAGE, input_tokens=30, cpu_seconds=9, gpu_seconds=1,
            memory_bytes=101, bytes_transferred=50))
        observer.record("finish", 11)
        summary = observer.summary()
        self.assertEqual(summary["exceeded"], sorted(LIMITS))
        self.assertEqual(summary["failure_reason"], "limit_exceeded")
