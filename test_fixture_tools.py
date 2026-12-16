import unittest

from fixture_tools import SyntheticTools
from ledger import digest


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.inputs = {"samples": [2, 5, 3], "controls": [1, -1, 2]}
        self.tools = SyntheticTools(self.inputs)
        self.args = {"input_sha256": digest(self.inputs), "index": 0}

    def test_stateless_result_from_frozen_samples(self):
        self.inputs["samples"][0] = 90
        result = self.tools.execute("pair_sum.v1", self.args)
        self.assertEqual(result, {"value": 7, "control": 0})
        result["value"] = 10
        self.assertEqual(self.tools.execute("pair_sum.v1", self.args)["value"], 7)

    def test_reject_unregistered_calls_and_malformed_arguments(self):
        for name in ("pair_sum", "shell", "__dict__", [], "pair_sum.v2"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.tools.execute(name, self.args)
        for change in ({"command": "arbitrary"}, {"input_sha256": "stale"},
                       {"index": True}, {"index": 2}, {"index": -1}, {"index": 0.0}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.tools.execute("pair_sum.v1", {**self.args, **change})

    def test_invalid_inputs_are_rejected(self):
        for samples in ([], [1], [True, 2, 3], [0.0, 1, 2], [1, 2]):
            with self.subTest(samples=samples), self.assertRaises(ValueError):
                SyntheticTools({**self.inputs, "samples": samples})
