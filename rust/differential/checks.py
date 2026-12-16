"""Fast unit tests of comparison semantics. These tests never claim native parity."""
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare as driver


class ComparisonTests(unittest.TestCase):
    def test_closed_comparison(self):
        for left, right in [(True, 1), (1, True), (1, 1.0), (False, None), ([], {}),
                            ({"replay": False}, {}), (1.0, False), ([1, 2], [2, 1]),
                            ([1, 2], [1, 2, 3]), (1.0, math.nan), (0.0, 2e-12)]:
            with self.subTest(left=left, right=right), self.assertRaises(ValueError):
                driver.compare(left, right)
        driver.compare({"x": [0.0, 1.0, 1e6]}, {"x": [1e-13, 1, 1e6 + 1e-7]})

    def test_ambiguous_or_nonfinite_wire(self):
        for wire in ('{"k":1,"k":2}', 'NaN', 'Infinity', '-1e500', '[]{}'):
            with self.subTest(wire=wire), self.assertRaises(ValueError):
                driver.decode(wire)

    def test_bound_host_counters_before_normalization(self):
        limits = dict.fromkeys(driver.LOGICAL | driver.HOST, 10)
        for name, value in [("cpu_seconds", -1), ("memory_bytes", 0), ("memory_bytes", True),
                            ("gpu_seconds", None), ("wall_seconds", 11)]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                driver.counters(dict(limits, **{name: value}), limits)
        self.assertEqual(driver.counters(limits, limits), dict.fromkeys(driver.LOGICAL, 10))

    def test_remaining_host_holds_cover_only_the_unspent_allowance(self):
        limits = dict(memory_bytes=20, cpu_seconds=3, wall_seconds=2)
        prior = [dict(memory_bytes=8, cpu_seconds=0.125, wall_seconds=0.5)]
        hold = dict(memory_bytes=20, cpu_seconds=2.875, wall_seconds=1.5)
        driver.verify_host_hold(hold, limits, prior)
        for name in driver.HOST:
            for delta in (-1, 1):
                with self.subTest(name=name, delta=delta), self.assertRaises(ValueError):
                    driver.verify_host_hold(dict(hold, **{name: hold[name] + delta}), limits, prior)

    def test_grant_and_provider_pins_are_bound_before_normalization(self):
        pin = driver.digest("test-manifest")
        job = dict(session=driver.digest("test-session"), scenario="retry")
        provider = dict(settings={}, strategy="survey", cli_sha256=driver.digest("cli"),
                        policy_sha256=driver.digest("policy"))
        payload = dict(turn=0)
        action = driver.digest([pin, job["session"], 0, "provider", payload, None])
        req = dict(action=action, kind="provider", payload=payload, retry_of=None)
        context = driver.digest(payload)
        request = driver.digest(dict(provider=provider, action_id=action, session=job["session"],
                                     context_sha256=context, scenario="retry", retry_of=None))
        observed = dict(provider, context_sha256=context, request_sha256=request)
        receipt = dict(result=dict(transport=dict(observed=observed)))
        records = [dict(request=req, receipt=receipt)]
        driver.verify_requests(provider, pin, job, records)
        with self.assertRaisesRegex(ValueError, "grant"):
            driver.verify_requests(provider, driver.digest("other"), job, records)
        with self.assertRaisesRegex(ValueError, "provider"):
            driver.verify_requests(provider, pin, dict(job, scenario=None), records)
        for name in ("request_sha256", "cli_sha256", "policy_sha256", "context_sha256"):
            original = observed[name]
            observed[name] = driver.digest("foreign")
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "provider"):
                driver.verify_requests(provider, pin, job, records)
            observed[name] = original

    def test_host_totals_include_overhead_but_delivery_excludes_it(self):
        limits = dict.fromkeys(driver.LOGICAL | driver.HOST, 10)
        overhead = dict(dict.fromkeys(driver.LOGICAL, 0), memory_bytes=4, wall_seconds=0.5, cpu_seconds=0.25)
        records = [dict(receipt=dict(usage=dict(memory_bytes=3, wall_seconds=1, cpu_seconds=0.5)))]
        row = dict(success=True, time_to_valid=1,
                   observed=dict(memory_bytes=4, wall_seconds=1.5, cpu_seconds=0.75))
        driver.verify_host_totals(records, overhead, row, limits)
        for key in driver.HOST | driver.LOGICAL:
            with self.subTest(key=key), self.assertRaises(ValueError):
                driver.verify_host_totals(records, dict(overhead, **{key: overhead[key] + 1}), row, limits)
        with self.assertRaisesRegex(ValueError, "delivery"):
            driver.verify_host_totals(records, overhead, dict(row, time_to_valid=0.5), limits)

    def test_source_pin(self):
        with TemporaryDirectory() as tmp:
            destination = Path(tmp) / "copy"
            driver.oracle.export(driver.BASE, destination)
            copied = driver.oracle.inventory(destination)
            self.assertEqual(len(copied), 151)
            (destination / "investigation.py").write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "inventory"):
                driver.oracle.inventory(destination)

    def test_reference_coverage_and_deliberate_differences(self):
        total = mutations = 0
        for seed in (101, 202):
            for adverse in (False, True):
                trace = driver.reference(seed, adverse)
                mutations += driver.negative_checks(trace)
                slots = trace["slots"]
                self.assertEqual(sum(s["status"] == "pending" for s in slots), 7 if adverse else 0)
                self.assertEqual(len({j["input_sha256"] for j in trace["assignments"]}), 6)
                self.assertEqual(trace["report"]["statistics"]["contrasts"]["C-B"]["role"], "primary")
                total += len(slots)
        self.assertEqual((total, mutations), (72, 36))


if __name__ == "__main__":
    unittest.main()
