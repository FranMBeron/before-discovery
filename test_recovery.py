"""Black-box recovery of an invented two-step trace with worker receipts."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

from fixture_tools import SyntheticTools
from harness.planning import Policy
from harness.runtime import Runtime
from ledger import digest
from mock_provider import ScriptedProvider


def context_rows(text):
    rows = [json.loads(line) for line in text.splitlines()]
    return {row["key"]: row for row in rows}


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.tools = SyntheticTools({"samples": [4, 2, 7], "controls": [1, -1, 1]})
        self.args = ("trial", digest("fixture"), self.tools, 16, Policy(2, 4096, 4))

    def resume(self, path):
        with patch.object(ScriptedProvider, "propose", side_effect=AssertionError), \
             patch.object(self.tools, "execute", side_effect=AssertionError):
            return Runtime(path, *self.args, resume=True)

    def plan(self, request, step):
        context = request.payload["context"]
        refs = []
        if step:
            rows = context_rows(context)
            self.assertIs(rows["plan-0"]["supported"], False)
            refs = [rows["tool-0"]["ref"]]
        else:
            self.assertEqual(context, "")
        provider = ScriptedProvider([{
            "name": "pair_sum.v1", "max_tokens": 3, "prediction": (5, 9)[step],
            "arguments": {"input_sha256": self.tools.input_sha256, "index": step},
            "refs": refs, "stop": "match",
        }])
        proposal, used = provider.propose(context, request.tokens)
        self.assertEqual(provider.calls, [context])
        return proposal, used

    def trace(self, path, interrupt):
        runtime = Runtime(path, *self.args)
        with patch.object(self.tools, "execute", wraps=self.tools.execute) as execute:
            for turn, kind in enumerate(("plan", "tool", "plan", "tool")):
                step = turn // 2
                available = runtime.remaining
                request = runtime.reserve_next()
                self.assertEqual(request.kind, kind)
                if interrupt:
                    # The worker retains the original authorization across restart.
                    runtime = self.resume(path)
                    self.assertEqual(runtime.status, "pending")
                    self.assertIsNone(runtime.reserve_next())
                    self.assertEqual(runtime.remaining, available - request.tokens)

                if kind == "plan":
                    reply, used = self.plan(request, step)
                    method = "submit"
                else:
                    result = self.tools.execute(request.payload["name"], request.payload["arguments"])
                    reply, used = {"result": result}, step + 1
                    method = "reconcile"

                if interrupt:
                    # Worker finished but its receipt has not reached the runtime.
                    runtime = self.resume(path)
                    self.assertIsNone(runtime.reserve_next())
                self.assertTrue(getattr(runtime, method)(request.action, used, reply))
                if interrupt:
                    # The acknowledgment was lost after the receipt was persisted.
                    runtime = self.resume(path)
                    self.assertFalse(getattr(runtime, method)(request.action, used, reply))
                self.assertEqual(runtime.remaining, available - used)

            self.assertEqual(execute.call_args_list, [
                call("pair_sum.v1", {"input_sha256": self.tools.input_sha256, "index": i})
                for i in (0, 1)
            ])
        self.assertEqual(runtime.status, "complete")
        self.assertEqual(runtime.result, {"value": 9, "control": 0})
        self.assertIsNone(runtime.reserve_next())
        self.assertEqual(runtime.remaining, 9)
        rows = context_rows(runtime.context)
        self.assertTrue(rows["plan-1"]["supported"])
        self.assertEqual(rows["plan-1"]["refs"], [rows["tool-0"]["ref"]])
        self.assertEqual(rows["plan-1"]["resolution_refs"], [rows["tool-1"]["ref"]])
        return runtime.context, runtime.remaining, runtime.result, json.loads(path.read_text())

    def test_restarts_at_every_plan_and_tool_boundary_match_uninterrupted_trace(self):
        baseline = self.trace(self.root / "continuous.json", False)
        recovered = self.trace(self.root / "interrupted.json", True)
        self.assertEqual(recovered, baseline)

    def test_recomputed_checksum_cannot_hide_inconsistent_projected_actions(self):
        path = self.root / "state.json"
        self.trace(path, False)
        original = path.read_text()
        for mutate in (
            lambda rows: rows[1]["proposal"]["arguments"].update(index=1),
            lambda rows: rows[0]["receipt"]["proposal"].update(prediction=3),
            lambda rows: rows[0].update(used=3),
            lambda rows: rows[2]["proposal"].update(context=""),
            lambda rows: rows[3]["proposal"].update(refs=[]),
            lambda rows: rows[2]["receipt"]["proposal"].update(refs=[digest("foreign")]),
        ):
            with self.subTest(change=mutate):
                body = json.loads(original)
                del body["sha256"]
                mutate(body["records"])
                body["sha256"] = digest(body)
                path.write_text(json.dumps(body))
                with self.assertRaises(ValueError):
                    self.resume(path)
                self.assertEqual(json.loads(path.read_text()), body)
