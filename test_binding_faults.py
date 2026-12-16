"""Offline regressions at the C authorization and receipt boundaries."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from benchmark import preview
import controller
from fixture_tools import ArithmeticDomain, SyntheticTools
from harness.planning import Policy
from harness.runtime import Runtime
from ledger import digest, file_digest
from tool_registry import IntegerArgument, Operation, Registry, ToolRegistry


class BindingFaultTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.inputs = {"samples": [1, 6, 4], "controls": [2, -2, 6]}
        self.tools = SyntheticTools(self.inputs)
        args = dict(input_sha256=self.tools.input_sha256, index=0)
        self.plan = dict(name="pair_sum.v1", arguments=args, refs=[],
                         prediction=7, max_tokens=1, stop="match")

    def runtime(self, name, resume=False):
        return Runtime(self.root / name, "fixture", digest("protocol"), self.tools, 20,
                       Policy(1, 512, 2), resume=resume)

    def test_request_payload_is_detached_on_every_access(self):
        for mode in ("direct", "prepared"):
            with self.subTest(mode=mode):
                runtime = self.runtime(mode)
                runtime.submit(runtime.reserve_next().action, 2, self.plan)
                if mode == "direct":
                    request = runtime.reserve_next()
                else:
                    self.assertTrue(runtime.prepare_next())
                    request = runtime.claim_prepared()

                request.payload["arguments"]["index"] = 1
                request.payload["refs"].append("foreign")
                self.assertEqual(request.payload, self.plan)
                result = self.tools.execute(request.payload["name"], request.payload["arguments"])
                self.assertTrue(runtime.reconcile(request.action, 0, {"result": result}))
                replay = self.runtime(mode, resume=True)
                self.assertEqual(replay.status, "complete")
                self.assertEqual(replay.result, {"value": 7, "control": 0})
                self.assertEqual(replay.remaining, 18)

    def test_instance_validator_override_cannot_authorize_another_input(self):
        runtime = self.runtime("pending")
        request = runtime.reserve_next()
        previous = (self.root / "pending").read_bytes()
        invalid = dict(self.plan, arguments=dict(input_sha256=digest("other"), index=50))
        with patch.object(self.tools, "validate", Registry.validate.__get__(self.tools)):
            with self.assertRaises(ValueError):
                runtime.submit(request.action, 2, invalid)
            with self.assertRaises(ValueError):
                self.runtime("fresh")
        self.assertFalse((self.root / "fresh").exists())
        self.assertEqual((self.root / "pending").read_bytes(), previous)
        replay = self.runtime("pending", resume=True)
        self.assertEqual(replay.status, "pending")
        self.assertTrue(replay.submit(request.action, 2, self.plan))

    def test_handlers_must_accept_the_registered_keyword_arguments(self):
        def positional(index, /):
            raise AssertionError("handler must never run")

        def extra(index, required):
            raise AssertionError("handler must never run")

        for handler in (digest, positional, extra):
            with self.subTest(handler=handler.__name__):
                path = self.root / handler.__name__
                with self.assertRaises(ValueError):
                    tools = ToolRegistry(self.tools.input_sha256, [
                        Operation("pair_sum.v1", (IntegerArgument("index", 0, 1),), handler)
                    ], implementation_sha256=digest("implementation"))
                    Runtime(path, "fixture", digest("protocol"), tools, 20,
                            Policy(1, 512, 2), domain=ArithmeticDomain())
                self.assertFalse(path.exists())

    def test_c_rejects_rehashed_wrong_action_or_redistributed_usage(self):
        plan = preview()
        job = next(item for item in plan["assignments"] if item["arm"] == "C")
        request = dict(session="fixture", route="runtime", protocol_sha256=digest("protocol"),
                       inputs=self.inputs, input_sha256=self.tools.input_sha256,
                       limits=plan["shared"]["limits"], brief="Sum first pairs.")
        image = controller._sources()
        launch = controller._launch
        for index, planning_cost in ((1, 2), (0, 1)):
            # Rebuild a fully linked history with the same session, total cost
            # and final report as the real worker. Only the script differs.
            def alternate(root, request, deadline):
                status, output, cpu = launch(root, request, deadline)
                self.assertEqual(status, "ok")
                packet = json.loads(output)
                state = root / "scratch/state.json"
                path = root / "scratch/alternate.json"
                original = json.loads(state.read_text())["records"]
                proposal = original[0]["receipt"]["proposal"]
                proposal["arguments"]["index"] = index
                ceiling = request["limits"]["tokens"]
                other = Runtime(path, request["session"], request["protocol_sha256"],
                                self.tools, ceiling, Policy(1, 512, 2))
                other.submit(other.reserve_next().action, planning_cost, proposal)
                other.reconcile(other.reserve_next().action, 2 - planning_cost, original[1]["receipt"])
                self.assertEqual(other.status, "complete")
                self.assertEqual(other.remaining, ceiling - packet["simulated_tokens"])
                self.assertEqual(digest(other.result), packet["report"]["evidence_sha256"])
                # Supply the full alternate history so the scripted receipt
                # checks are challenged even with a matching durable ledger.
                path.replace(state)
                path.with_suffix(".json.ledger").replace(state.with_suffix(".json.ledger"))
                packet["state_sha256"] = file_digest(state)
                return status, json.dumps(packet, sort_keys=True).encode(), cpu

            with self.subTest(index=index, planning_cost=planning_cost), \
                    patch("controller._launch", side_effect=alternate), \
                    patch("controller._receipt", wraps=controller._receipt) as check:
                row, observer = controller._trial(job, request, image)
                check.assert_called_once()
                self.assertEqual(row["status"], "rejected")
                self.assertIsNone(row["report"])
                self.assertEqual(observer["attempts"], 1)
                self.assertEqual(observer["failure_reason"], "rejected")
