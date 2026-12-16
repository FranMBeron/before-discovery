from dataclasses import FrozenInstanceError, replace
import unittest
from unittest.mock import Mock

from fixture_tools import SyntheticTools
from ledger import digest
from tool_registry import IntegerArgument, Operation, ToolRegistry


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


class ToolRegistryTests(unittest.TestCase):
    def setUp(self):
        self.ref = digest("integer-fixture")
        self.x = IntegerArgument("x", -2, 2)
        self.y = IntegerArgument("y", 0, 3)
        self.first = Operation("add.v1", (self.x, self.y), lambda x, y: {"value": x + y})
        self.second = Operation("product.v2", (self.x, self.y), lambda x, y: {"value": x * y})
        self.args = dict(input_sha256=self.ref, x=-2, y=3)

    def test_register_two_distinct_handlers_and_freeze_specs(self):
        entries = [self.first, self.second]
        tools = ToolRegistry(self.ref, entries)
        entries.clear()
        with self.assertRaises(FrozenInstanceError):
            self.x.maximum = 4
        with self.assertRaises(FrozenInstanceError):
            self.second.name = "product.v9"
        self.assertEqual(tools.execute("add.v1", self.args), {"value": 1})
        self.assertEqual(tools.execute("product.v2", self.args), {"value": -6})
        self.assertEqual(self.args["input_sha256"], self.ref)

    def test_schema_hash_tracks_names_versions_and_bounds_only(self):
        def fingerprint(*entries):
            return ToolRegistry(self.ref, entries).registry_sha256

        expected = fingerprint(self.first, self.second)
        reordered = replace(self.first, arguments=(self.y, self.x), handler=Mock())
        other = ToolRegistry(digest("other"), [self.second, reordered])
        self.assertEqual(other.registry_sha256, expected)
        self.assertNotEqual(fingerprint(self.first), expected)
        for changed in (replace(self.second, name="product.v1"),
                        replace(self.second, arguments=(replace(self.x, minimum=-3), self.y)),
                        replace(self.second, arguments=(replace(self.x, name="z"), self.y))):
            self.assertNotEqual(fingerprint(self.first, changed), expected)

    def test_reject_bad_registration(self):
        for name in ("add", "add.v0", "add.v01", "add.v-1", "add.v1()", "add.v1.extra", 1):
            with self.subTest(name=name), self.assertRaises(ValueError):
                replace(self.first, name=name)
        for bounds in (("x", True, 1), ("x", 0, 1.0), ("x", 3, 2), ("input_sha256", 1, 1)):
            with self.subTest(bounds=bounds), self.assertRaises(ValueError):
                IntegerArgument(*bounds)
        for args in ([self.x], (self.x, self.x), ("x",)):
            with self.assertRaises(ValueError):
                replace(self.first, arguments=args)
        with self.assertRaises(ValueError):
            replace(self.first, handler="untrusted text")
        with self.assertRaises(ValueError):
            ToolRegistry(self.ref, [self.first, self.first])
        with self.assertRaises(ValueError):
            ToolRegistry("0" * 64, [self.first])

    def test_rejected_calls_and_validation_never_run_the_handler(self):
        handler = Mock()
        tools = ToolRegistry(self.ref, [replace(self.first, handler=handler)])
        tools.validate("add.v1", self.args)
        for change in ({"x": True}, {"y": 4}, {"y": "1"}, {"input_sha256": digest("other")},
                       {"unknown": 2}, {"x": -3}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                tools.execute("add.v1", dict(self.args, **change))
        with self.assertRaises(ValueError):
            tools.execute("add.v1", {"x": 0, "y": 0})
        handler.assert_not_called()
