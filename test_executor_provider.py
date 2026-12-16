"""Disposable Codex JSONL fixtures and process-free executor receipt replay."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from codex_transport import CodexError, CodexTransport
from executor_provider import identity, plan, validate
from ledger import digest, file_digest


class ExecutorProviderTests(unittest.TestCase):
    def test_ephemeral_processes_and_explicit_turn_context(self):
        calls = []
        real_popen = subprocess.Popen

        def launch(argv, **kwargs):
            cwd = Path(kwargs["cwd"])
            self.assertEqual(argv[:2], [Path(sys.executable).resolve(), "-IS"])
            executable = Path(argv[2])
            self.assertEqual(executable.name, "fake-codex")
            self.assertEqual(file_digest(executable), identity()["cli_sha256"])
            self.assertEqual(kwargs["env"], dict(HOME=str(cwd), CODEX_HOME=str(cwd),
                                                BD_REQUEST_SHA256=kwargs["env"]["BD_REQUEST_SHA256"]))
            self.assertEqual(argv[argv.index("--model") + 1], identity()["settings"]["revision"])
            self.assertNotIn("untrusted", str(argv))
            self.assertFalse(kwargs.get("shell"))
            calls.append((cwd, executable, kwargs["env"]["BD_REQUEST_SHA256"]))
            return real_popen(argv, **kwargs)

        with TemporaryDirectory() as root:
            marker = Path(root, "untrusted")
            context = {"brief": f"$(touch {marker})", "turns": []}
            charges = []
            with patch("planner_transport.subprocess.Popen", side_effect=launch):
                for arm in "ABC":
                    session = f"session-{arm}"
                    for i, op in enumerate(("continue", "retry", "abstain")):
                        action = f"{arm}-{i}"
                        decision = dict(op=op, value=0)
                        receipt = plan(action, session, context, decision)
                        self.assertEqual(receipt["decision"], decision)
                        self.assertEqual(receipt["transport"]["request_sha256"], calls[-1][2])
                        self.assertEqual(receipt["transport"]["usage"], identity()["usage"])
                        self.assertEqual(receipt["tokens"], 15)
                        self.assertGreater(receipt["bytes"], 0)
                        self.assertEqual(len(calls), len(charges) + 1)
                        charges.append(receipt["cost"])
                        validate(receipt, action, session, context)
                        context["turns"].append(decision)
                    context["turns"].clear()
            self.assertFalse(marker.exists())
        self.assertEqual(sum(charges), 18)
        for keys in zip(*calls):
            self.assertEqual(len(set(keys)), 9)
        self.assertTrue(all(not cwd.exists() and not cli.exists() for cwd, cli, _ in calls))

    def test_bad_event_streams_rejected_by_transport_without_implicit_retry(self):
        parse = CodexTransport._parse
        with patch.object(CodexTransport, "_parse", autospec=True, side_effect=parse) as parser:
            faults = ("alias", "fallback", "unknown", "partial", "malformed", "session", "action")
            for i, fault in enumerate(faults, 1):
                with self.subTest(fault=fault), self.assertRaises(ValueError) as failure:
                    plan(f"turn-{i}", "trial", {}, dict(op="continue", value=0), fault)
                self.assertIsInstance(failure.exception.__cause__, CodexError)
                self.assertEqual(parser.call_count, i)

    def test_invalid_claims_cancellation_and_untyped_decisions_never_dispatch(self):
        cancelled = Event()
        cancelled.set()
        decision = dict(op="read", value=0)
        with patch("planner_transport.subprocess.Popen", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "cancelled"):
                plan("turn", "trial", {}, decision, cancel=cancelled)
            for action, session, context in (("", "trial", {}), ("turn", "../trial", {}),
                                             ("turn", "trial", ["bad"]), ("turn", "trial", {1: 1}),
                                             ("turn", "trial", {"data": "x" * 65536})):
                with self.assertRaises(ValueError):
                    plan(action, session, context, decision)
            for invalid in (dict(decision, op="shell"), dict(decision, value=False),
                            dict(decision, value=3), dict(decision, cmd="extra"), {}, None):
                with self.assertRaises(ValueError):
                    plan("turn", "trial", {}, invalid)

    def test_reopen_receipt_twice_without_a_provider_then_reject_scope_and_cost_drift(self):
        context = {"evidence": [digest("test")]}
        receipt = plan("turn", "trial", context, dict(op="stack", value=-2))
        with patch("planner_transport.subprocess.Popen", side_effect=AssertionError):
            for _ in range(2):
                validate(json.loads(json.dumps(receipt)), "turn", "trial", context)
            for scope in (("new", "trial", context), ("turn", "other", context), ("turn", "trial", {})):
                with self.assertRaises(ValueError):
                    validate(receipt, *scope)
            for path, value in (("action_id", "new"), ("session", "other"), ("cost", 2.0),
                                ("decision.value", 2), ("tokens", 14), ("bytes", 0),
                                ("transport.cli_sha256", digest("other")),
                                ("transport.observed.model", "gpt-6.3-astra"),
                                ("transport.settings.effort", "low"),
                                ("transport.settings.sampling.seed", 0),
                                ("transport.observed.fallback", True),
                                ("transport.usage.cached_tokens", None),
                                ("transport.usage.input_tokens", 10),
                                ("transport.usage.reasoning_tokens", 0)):
                altered = deepcopy(receipt)
                *parents, field = path.split(".")
                node = altered
                for key in parents:
                    node = node[key]
                node[field] = value
                with self.subTest(field=path), self.assertRaises(ValueError):
                    validate(altered, "turn", "trial", context)
