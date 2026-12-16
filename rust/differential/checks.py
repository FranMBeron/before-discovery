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
