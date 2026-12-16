import json
import unittest

from harness.memory import Memory
from ledger import digest


def records(memory, limit=4096):
    return [json.loads(line) for line in memory.context(limit).split("\n") if line]


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.memory = Memory("trial-1")

    def test_references_are_content_bound_and_trial_local(self):
        artifact = {"raw": [42], "label": "private payload"}
        ref = self.memory.observe("step", "counted", artifact)
        self.assertEqual(ref, self.memory.observe("step", "counted", dict(reversed(artifact.items()))))
        snapshot = self.memory.context(4096)
        self.assertNotIn("private payload", snapshot)
        self.assertEqual(records(self.memory)[0]["artifact_sha256"], digest(artifact))
        other = Memory("trial-2")
        foreign = other.observe("step", "counted", artifact)
        self.assertNotEqual(ref, foreign)
        with self.assertRaises(ValueError):
            self.memory.validate_refs([foreign])
        with self.assertRaises(ValueError):
            Memory("trial-1").validate_refs([ref])
        artifact["raw"].append(7)
        for summary, data, failed in (("counted", artifact, False), ("other", {}, False),
                                      ("counted", {"raw": [42], "label": "private payload"}, True)):
            with self.assertRaises(ValueError):
                self.memory.observe("step", summary, data, failed)
            self.assertNotEqual(ref, Memory("trial-1").observe("step", summary, data, failed))
        self.assertEqual(self.memory.context(4096), snapshot)

    def test_hypothesis_lifecycle_is_idempotent_and_preserves_both_sets_of_refs(self):
        for supported in (True, False):
            memory = Memory("trial")
            initial = memory.observe("first", "sample", {})
            refs = [initial]
            memory.hypothesize("h", "even", refs)
            refs.clear()
            result = memory.observe("second", "check", {})
            memory.resolve("h", supported, [result])
            snapshot = memory.context(4096)
            memory.hypothesize("h", "even", [initial])
            memory.resolve("h", supported, [result])
            with self.assertRaises(ValueError):
                memory.hypothesize("h", "odd", [initial])
            with self.assertRaises(ValueError):
                memory.resolve("h", not supported, [result])
            with self.assertRaises(ValueError):
                memory.resolve("h", supported, [initial])
            self.assertEqual(snapshot, memory.context(4096))
            hypothesis = next(row for row in records(memory) if row["key"] == "h")
            self.assertIs(hypothesis["supported"], supported)
            self.assertEqual(hypothesis["refs"], [initial])
            self.assertEqual(hypothesis["resolution_refs"], [result])

    def test_invalid_references_and_failed_work_cannot_decide_a_hypothesis(self):
        failed = self.memory.observe("error", "timed out", {}, failed=True)
        success = self.memory.observe("step", "complete", {})
        self.memory.hypothesize("h", "even", [])
        snapshot = self.memory.context(4096)
        for refs in (None, success, (success,), [[]], [success, success], [success, "missing"]):
            with self.subTest(refs=refs):
                with self.assertRaises(ValueError):
                    self.memory.validate_refs(refs)
                with self.assertRaises(ValueError):
                    self.memory.hypothesize("new", "even", refs)
                with self.assertRaises(ValueError):
                    self.memory.resolve("h", True, refs)
        for key, supported, refs in (("unknown", True, [success]), ("h", 1, [success]),
                                     ("h", False, []), ("h", True, [failed])):
            with self.assertRaises(ValueError):
                self.memory.resolve(key, supported, refs)
        self.assertEqual(snapshot, self.memory.context(4096))
        self.memory.validate_refs([failed])

    def test_context_prioritizes_open_questions_references_and_prior_failures(self):
        first = self.memory.observe("first", "sample", {})
        self.memory.hypothesize("open", "even", [first])
        self.memory.observe("error", "timed out", {}, failed=True)
        self.memory.hypothesize("closed", "odd", [])
        latest = self.memory.observe("latest", "unrelated", {})
        self.memory.resolve("closed", False, [latest])
        lines = self.memory.context(4096).split("\n")
        self.assertEqual([json.loads(line)["key"] for line in lines],
                         ["open", "first", "error", "latest", "closed"])
        self.assertTrue(json.loads(lines[2])["failed"])
        for count in range(len(lines) + 1):
            expected = "\n".join(lines[:count])
            self.assertEqual(self.memory.context(len(expected.encode())), expected)

    def test_context_keeps_complete_records_within_utf8_limit(self):
        self.memory.hypothesize("short", "count ≥ 3\n🚀", [])
        line = self.memory.context(4096)
        self.assertEqual(json.loads(line)["prediction"], "count ≥ 3\n🚀")
        self.memory.hypothesize("large", "x" * 500, [])
        limit = len(line.encode())
        self.assertEqual(self.memory.context(limit), line)
        self.assertEqual(self.memory.context(limit - 1), "")
        for invalid in (True, -1, 3.5, None):
            with self.assertRaises(ValueError):
                self.memory.context(invalid)

    def test_rebuilding_from_retried_deltas_keeps_recency_and_context(self):
        def replay(retry):
            memory = Memory("trial")
            initial = memory.observe("one", "sample", {"n": 1})
            memory.hypothesize("first", "even", [initial])
            memory.observe("two", "sample", {"n": 2})
            memory.hypothesize("second", "odd", [initial])
            if retry:
                memory.observe("one", "sample", {"n": 1})
                memory.hypothesize("first", "even", [initial])
            return memory

        original, retried = replay(False), replay(True)
        self.assertEqual(records(original)[0]["key"], "second")
        for limit in (0, 200, 500, 4096):
            self.assertEqual(original.context(limit), retried.context(limit))

    def test_invalid_inputs_leave_no_records(self):
        for value in ("", " ", 1, None, "\ud800"):
            with self.assertRaises(ValueError):
                Memory(value)
            with self.assertRaises(ValueError):
                self.memory.observe(value, "summary", {})
            with self.assertRaises(ValueError):
                self.memory.observe("step", value, {})
            with self.assertRaises(ValueError):
                self.memory.hypothesize("h", value, [])
        cycle = {}
        cycle["x"] = cycle
        for data in ([], {"x": float("nan")}, {"x": set()}, {"x": {1: "a"}}, {"x": ()},
                     {"x": "\ud800"}, cycle):
            with self.assertRaises(ValueError):
                self.memory.observe("step", "summary", data)
        with self.assertRaises(ValueError):
            self.memory.observe("step", "summary", {}, 0)
        self.assertEqual(self.memory.context(4096), "")
