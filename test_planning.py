import unittest

from fixture_tools import SyntheticTools
from harness.memory import Memory
from harness.planning import Policy, validate_proposal


class PlanningTests(unittest.TestCase):
    def setUp(self):
        self.tools = SyntheticTools({"samples": [2, 5], "controls": [1, -1]})
        self.memory = Memory("local")
        self.ref = self.memory.observe("one", "sample", {"value": 5})
        self.proposal = {
            "name": "pair_sum.v1", "arguments": {"input_sha256": self.tools.input_sha256, "index": 0},
            "prediction": 7, "refs": [self.ref], "max_tokens": 3, "stop": "match",
        }

    def test_validated_copy_cannot_be_redirected(self):
        plan = validate_proposal(self.proposal, self.tools, self.memory, 3)
        self.proposal["arguments"]["index"] = 1
        self.proposal["refs"].clear()
        self.assertEqual(plan["arguments"]["index"], 0)
        self.assertEqual(plan["refs"], [self.ref])

    def test_reject_unknown_fields_stale_refs_overspend_and_invalid_types(self):
        for fields in (
            {"name": "shell"}, {"command": "ignored?"}, {"refs": ["other"]},
            {"arguments": {}}, {"stop": "forever"}, {"prediction": False},
            {"max_tokens": True}, {"max_tokens": 0}, {"max_tokens": 4},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                validate_proposal({**self.proposal, **fields}, self.tools, self.memory, 3)
        for key in self.proposal:
            reduced = dict(self.proposal)
            del reduced[key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                validate_proposal(reduced, self.tools, self.memory, 3)

    def test_finite_bounds_required(self):
        for key in ("steps", "context_bytes", "planning_tokens"):
            for bad in (0, True, 1.0, None, -1):
                with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                    Policy(**{key: bad})
