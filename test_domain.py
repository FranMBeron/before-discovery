import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fixture_tools import ArithmeticDomain, SyntheticTools
from harness.domain import Domain
from harness.planning import Policy
from harness.runtime import Runtime
from ledger import digest
from tool_registry import Operation, Registry, ToolRegistry


class DomainTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tools = SyntheticTools({"samples": [1, 2], "controls": [1, -1]})
        self.args = (Path(tmp.name) / "state", "trial", digest("protocol"),
                     self.tools, 20, Policy())
        self.runtime = Runtime(*self.args)

    def test_version_and_code_are_bound_even_if_arguments_are_identical(self):
        for obj, attr, new in (
            (self.tools.domain, "version", "arithmetic.v2"),
            (self.tools.domain, "implementation_sha256", digest("new validation")),
            (self.tools, "_implementation", digest("new handlers")),
        ):
            with self.subTest(attr=attr), patch.object(obj, attr, new):
                with self.assertRaises(ValueError):
                    self.runtime.reserve_next()
                with self.assertRaises(ValueError):
                    Runtime(*self.args, resume=True)
        self.assertEqual(Runtime(*self.args, resume=True).remaining, 20)

    def test_unversioned_or_unpinned_contract_cannot_start(self):
        for attr, value in (("version", "latest"), ("implementation_sha256", "0"*64)):
            with patch.object(self.tools.domain, attr, value), self.assertRaises(ValueError):
                Runtime(*self.args, resume=True)

    def test_domain_must_implement_both_methods_before_charging(self):
        for method in ("assess", "validate_prediction"):
            path = self.args[0].with_name(method)
            with patch.object(self.tools.domain, method, None), self.assertRaises(ValueError):
                Runtime(path, *self.args[1:])
            self.assertFalse(path.exists())

    def test_inherited_protocol_stubs_and_nonexecuting_validators_are_rejected(self):
        class Incomplete(Domain):
            version = "incomplete.v1"
            implementation_sha256 = digest("declaration")

        class Deferred(ArithmeticDomain):
            async def validate_prediction(self, name, prediction):
                raise ValueError("not synchronous")

        class WrongArity(ArithmeticDomain):
            def assess(self, plan):
                return "missing result", True

        for domain in (Incomplete(), Deferred(), WrongArity()):
            path = self.args[0].with_name(type(domain).__name__)
            with self.subTest(domain=type(domain).__name__), self.assertRaises(ValueError):
                Runtime(path, *self.args[1:], domain=domain)

    def test_inherited_pin_cannot_reverse_a_completed_decision(self):
        class Inverted(ArithmeticDomain):
            def assess(self, plan, result):
                summary, match = super().assess(plan, result)
                return summary, not match

        path = self.args[0].with_name("decision")
        args = (path, *self.args[1:-1], Policy(planning_tokens=3))
        runtime = Runtime(*args)
        self._first_step(runtime, self.tools, prediction=3)
        self.assertEqual(runtime.status, "complete")
        with self.assertRaises(ValueError):
            Runtime(*args, domain=Inverted(), resume=True)
        with patch.object(ArithmeticDomain, "assess", Inverted.assess):
            with self.assertRaises(ValueError):
                runtime.reserve_next()
        self.assertEqual(Runtime(*args, resume=True).status, "complete")

    def test_swapping_registered_handler_does_not_reuse_checkpoint(self):
        def original():
            return {"value": 1, "control": 0}

        def replacement():
            return {"value": 2, "control": 0}

        def tools(handler):
            return ToolRegistry(digest("inputs"), [Operation("pair_sum.v1", (), handler)],
                                implementation_sha256=digest("shared module"))

        path = self.args[0].with_name("handlers")
        args = (path, *self.args[1:3])
        Runtime(*args, tools(original), *self.args[4:], domain=ArithmeticDomain())
        with self.assertRaises(ValueError):
            Runtime(*args, tools(replacement), *self.args[4:], domain=ArithmeticDomain(), resume=True)

    def test_ambiguous_anonymous_code_cannot_be_pinned_for_recovery(self):
        handlers = (lambda: {"value": 1, "control": 0}, lambda: {"value": 2, "control": 0})
        for i, handler in enumerate(handlers):
            tools = ToolRegistry(digest("raw"), [Operation("pair_sum.v1", (), handler)],
                                 implementation_sha256=digest("same source"))
            path = self.args[0].with_name(f"unnamed-{i}")
            with self.subTest(i=i), self.assertRaises(ValueError):
                Runtime(path, *self.args[1:3], tools, *self.args[4:], domain=ArithmeticDomain())
            self.assertFalse(path.exists())

    def test_registry_dispatch_implementation_is_part_of_the_contract(self):
        def replacement(self, name, arguments):
            return {"value": 2, "control": 0}

        with patch.object(ToolRegistry, "execute", replacement):
            with self.assertRaises(ValueError):
                Runtime(*self.args, resume=True)

    def test_registry_stubs_and_invalid_arity_cannot_authorize_stale_inputs(self):
        class Unchecked(SyntheticTools):
            validate = Registry.validate

        class EmptyDispatch(SyntheticTools):
            execute = Registry.execute

        class MissingArguments(SyntheticTools):
            def validate(self, name):
                return None

        for cls in (Unchecked, EmptyDispatch, MissingArguments):
            path = self.args[0].with_name(cls.__name__)
            tools = cls({"samples": [1, 2], "controls": [1, -1]})
            with self.subTest(cls=cls.__name__), self.assertRaises(ValueError):
                Runtime(path, *self.args[1:3], tools, *self.args[4:])

    def _first_step(self, runtime, tools, prediction):
        args = {"input_sha256": tools.input_sha256, "index": 0}
        proposal = dict(name="pair_sum.v1", arguments=args, prediction=prediction,
                        refs=[], max_tokens=1, stop="match")
        runtime.submit(runtime.reserve_next().action, 2, proposal)
        dispatch = runtime.reserve_next()
        runtime.reconcile(dispatch.action, 1, {"result": tools.execute("pair_sum.v1", args)})
        return json.loads(runtime.context.splitlines()[0])["ref"]

    def test_same_observation_cannot_transfer_between_trial_bindings(self):
        def run(label, protocol, last):
            tools = SyntheticTools({"samples": [1, 2, last], "controls": [1, -1, 0]})
            path = self.args[0].with_name(label)
            runtime = Runtime(path, "trial", digest(protocol), tools, 20, Policy(planning_tokens=3))
            return runtime, self._first_step(runtime, tools, prediction=4)

        _, old = run("first", "protocol", 3)
        for label, protocol, last in (("new_data", "protocol", 5), ("new_plan", "other", 3)):
            with self.subTest(change=label):
                runtime, current = run(label, protocol, last)
                runtime.submit(runtime.reserve_next().action, 2, {"abstain": "done", "refs": [old]})
                self.assertEqual(runtime.status, "rejected")
                self.assertNotEqual(current, old)
