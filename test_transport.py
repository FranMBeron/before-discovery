"""Invented planner turns only. No external models, account or campaigns."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from ledger import digest
from transport import Fixture, trusted_child, validate_identity, validate_receipt


def context(**updates):
    view = dict(turn=0, operations={"raw": {}}, field=dict(bounds=[-10, 10]),
                observations=[], remaining=10)
    return dict(view, **updates)


class OfflineTurns(unittest.TestCase):
    def setUp(self):
        self.provider = Fixture()

    def test_temporary_backpressure_keeps_one_process_and_one_bill(self):
        # A descriptor can stop being ready after a selector event. Simulate
        # EAGAIN on both sides of the same in-flight grant, then a short write.
        from transport import _Process
        original = _Process._exchange
        seen = []

        def exchange(process, proc, context, deadline):
            read, write = os.read, os.write

            def input_pipe(fd, data):
                if fd == proc.stdin.fileno() and "write" not in seen:
                    seen.append("write")
                    raise BlockingIOError
                return write(fd, data[:101])

            def output_pipe(fd, size):
                if fd == proc.stdout.fileno() and "read" not in seen:
                    seen.append("read")
                    raise BlockingIOError
                return read(fd, size)
            with patch("os.write", input_pipe), patch("os.read", output_pipe):
                return original(process, proc, context, deadline)

        view = context(brief="a" * 3000)
        with patch.object(_Process, "_exchange", exchange), \
                patch("subprocess.Popen", wraps=subprocess.Popen) as launch:
            receipt = self.provider.turn("bounded", "trial", view)
        self.assertEqual(launch.call_count, 1)
        self.assertEqual(seen, ["write", "read"])
        self.provider.validate(receipt, "bounded", "trial", view)

    def test_two_doubles_one_caller_and_fresh_children(self):
        spawned = []
        run = subprocess.Popen

        def inspect(argv, **kwargs):
            cwd, env = Path(kwargs["cwd"]), kwargs["env"]
            self.assertTrue(trusted_child(argv[0], argv, cwd, env))
            self.assertEqual(env, dict(HOME=str(cwd), TMPDIR=str(cwd)))
            self.assertNotIn("opaque", str(argv))
            self.assertFalse(kwargs.get("shell"))
            spawned.append(cwd)
            return run(argv, **kwargs)

        def converse(provider, brief):
            first = provider.turn("call-1", "session", context(brief=brief))
            # The second step sees only this session's explicit public evidence.
            next_view = context(turn=1, brief=brief, remaining=9,
                                observations=[dict(stride=1, samples=[
                                    dict(dx=i, flux=9 if i == -3 else 0, uncertainty=1)
                                    for i in range(-10, 1)])])
            second = provider.turn("call-2", "session", next_view)
            self.assertEqual(second["decision"]["value"], -3)
            self.assertNotEqual(first["transport"]["observed"]["context_sha256"],
                                second["transport"]["observed"]["context_sha256"])
            return first

        with TemporaryDirectory() as root, patch("subprocess.Popen", side_effect=inspect):
            marker = Path(root) / "opaque"
            brief = f"$(touch {marker})"
            survey = converse(Fixture("survey"), brief)
            partition = converse(Fixture("partition"), brief)
            self.assertNotEqual(survey["decision"], partition["decision"])
            self.assertFalse(marker.exists())
            self.assertEqual(len(set(spawned)), 4)
            self.assertFalse(any(path.exists() for path in spawned))
            with self.assertRaises(ValueError):
                Fixture("partition").validate(survey, "call-1", "session", context(brief=brief))
        with self.assertRaises(TypeError):
            self.provider.turn("call", "session", context(), decision={"op": "stop"})
        with self.assertRaises(ValueError):
            Fixture("unregistered")

    def test_audit_checks_exact_interpreter_sources_and_environment(self):
        def inspect(argv, **kwargs):
            cwd, env = Path(kwargs["cwd"]), kwargs["env"]
            self.assertTrue(trusted_child(argv[0], argv, cwd, env))
            for args, variables in ((argv + ["extra"], env), (argv, dict(env, PATH="wrong")),
                                    ([argv[0], "-c", *argv[2:]], env),
                                    (argv[:-1] + ["{}"], env)):
                self.assertFalse(trusted_child(argv[0], args, cwd, variables))
            self.assertFalse(trusted_child("/other", argv, cwd, env))
            for path in cwd.iterdir():
                data = path.read_bytes()
                path.write_bytes(data + b" ")
                self.assertFalse(trusted_child(argv[0], argv, cwd, env))
                path.write_bytes(data)
            raise InterruptedError

        with patch("subprocess.Popen", side_effect=inspect), self.assertRaises(ValueError):
            self.provider.turn("call", "session", context())

    def test_identity_independent_of_supplied_provider(self):
        for strategy in ("survey", "partition"):
            spec = Fixture(strategy).identity()
            validate_identity(spec)
            for key, value in (("cli_sha256", digest("other")), ("policy_sha256", digest("other")),
                               ("settings", dict(spec["settings"], fallback=True)),
                               ("settings", dict(spec["settings"], revision="gpt-6.3-astra")),
                               ("strategy", "custom"), ("tokens", True), ("cost", 0)):
                fake = dict(spec, **{key: value})
                with patch.object(Fixture, "identity", return_value=fake), self.assertRaises(ValueError):
                    validate_identity(fake)

    def test_precise_context_ceiling_and_measured_bill(self):
        spec = self.provider.identity()
        self.assertEqual(spec["tokens"], spec["settings"]["context_window"])
        view = context(brief="")
        size = len(json.dumps(view, sort_keys=True, separators=(",", ":")).encode())
        view["brief"] = "x" * (spec["max_prompt_bytes"] - size)
        receipt = self.provider.turn("call", "session", view)
        usage = receipt["transport"]["usage"]
        self.assertEqual(usage["input_tokens"], 512)
        self.assertEqual(receipt["tokens"], 512 + usage["output_tokens"])
        self.assertEqual(receipt["cost"], 4)
        for key in ("cost", "tokens", "bytes"):
            self.assertLessEqual(receipt[key], spec[key])
        with patch("subprocess.Popen", side_effect=AssertionError):
            for invalid in (dict(view, brief=view["brief"] + "a"), context(brief="☁" * 6000),
                            context(turn=True), context(turn=-1), context(brief=float("nan")),
                            context(brief={1: True}), None):
                with self.assertRaises(ValueError):
                    self.provider.turn("call", "session", invalid)
            with self.assertRaisesRegex(ValueError, "response exceeds"):
                self.provider.validate(dict(receipt, decision={"extra": "x" * 4096}),
                                       "call", "session", view)

    def test_one_billed_transient_and_explicit_fresh_retry(self):
        view = context()
        first = self.provider.turn("first", "session", view, scenario="retry")
        self.assertEqual(first["status"], "transient")
        self.assertIsNone(first["decision"])
        retry = self.provider.turn("second", "session", view, scenario="retry", retry_of="first")
        self.assertEqual(retry["status"], "ok")
        self.assertEqual(first["cost"] + retry["cost"], 4)
        self.assertEqual(first["transport"]["observed"]["context_sha256"],
                         retry["transport"]["observed"]["context_sha256"])
        self.assertNotEqual(first["transport"]["observed"]["request_sha256"],
                            retry["transport"]["observed"]["request_sha256"])
        with patch("subprocess.Popen", side_effect=AssertionError):
            self.provider.validate(first, "first", "session", view, scenario="retry")
            self.provider.validate(retry, "second", "session", view, scenario="retry", retry_of="first")
            for prior in (None, "other", "second"):
                with self.assertRaises(ValueError):
                    self.provider.validate(retry, "second", "session", view,
                                           scenario="retry", retry_of=prior)
            for scenario, turn in (("retry", 1), ("crash", 0), ("unknown", 0), (None, 0)):
                with self.assertRaises(ValueError):
                    self.provider.turn("second", "session", context(turn=turn),
                                       scenario=scenario, retry_of="first")

    def test_unverifiable_outcomes_never_trigger_implicit_retry(self):
        with patch("subprocess.Popen", wraps=subprocess.Popen) as start:
            for i, case in enumerate(("alias", "fallback", "malformed", "unknown", "crash"), 1):
                with self.subTest(case=case), self.assertRaises(ValueError):
                    self.provider.turn(f"action-{i}", "session", context(), scenario=case)
                self.assertEqual(start.call_count, i)

    def test_cancel_before_and_during_dispatch(self):
        cancelled = Event()
        cancelled.set()
        with patch("subprocess.Popen", side_effect=AssertionError), self.assertRaisesRegex(ValueError, "cancelled"):
            self.provider.turn("first", "session", context(), cancel=cancelled)
        cancelled.clear()
        spawned = []
        launch = subprocess.Popen

        def interrupt(*args, **kwargs):
            child = launch(*args, **kwargs)
            spawned.append(child)
            cancelled.set()
            return child

        with patch("subprocess.Popen", side_effect=interrupt), self.assertRaisesRegex(ValueError, "cancelled"):
            self.provider.turn("second", "session", context(), cancel=cancelled)
        self.assertEqual(len(spawned), 1)
        self.assertIsNotNone(spawned[0].poll())

    def test_replay_twice_then_reject_scope_settings_and_accounting_drift(self):
        receipt = self.provider.turn("call", "session", context())
        with patch("subprocess.Popen", side_effect=AssertionError), \
                patch("autonomy_fixture.fixture", side_effect=AssertionError):
            for _ in range(2):
                self.provider.validate(json.loads(json.dumps(receipt)), "call", "session", context())
            for scope in (("other", "session", context()), ("call", "other", context()),
                          ("call", "session", context(turn=1))):
                with self.assertRaises(ValueError):
                    self.provider.validate(receipt, *scope)
            for path, value in (
                ("decision.op", "submit"), ("status", "transient"), ("cost", 2.0),
                ("tokens", 0), ("bytes", 0), ("transport.usage", None),
                ("transport.usage.cached_tokens", False), ("transport.usage.reasoning_tokens", 1),
                ("transport.usage.output_tokens", None), ("transport.usage.input_tokens", 0),
                ("transport.observed.cli_sha256", digest("changed")),
                ("transport.observed.policy_sha256", digest("changed")),
                ("transport.observed.request_sha256", digest("changed")),
                ("transport.observed.settings.provider", "other"),
                ("transport.observed.settings.revision", "gpt-6.3-astra"),
                ("transport.observed.settings.context_window", 998),
                ("transport.observed.settings.fallback", True),
                ("transport.observed.settings.effort", "low"),
                ("transport.observed.settings.tier", "flex"),
                ("transport.observed.settings.sampling.seed", 1),
                ("transport.observed.settings.sampling.top_p", 1),
                ("transport.observed.settings.sampling.temperature", False),
                ("transport.observed.settings.unobservable", ["temperature"]),
            ):
                altered = deepcopy(receipt)
                *parents, field = path.split(".")
                node = altered
                for parent in parents:
                    node = node[parent]
                node[field] = value
                with self.subTest(path=path), self.assertRaises(ValueError):
                    self.provider.validate(altered, "call", "session", context())

    def test_frozen_validator_does_not_consult_the_supplied_provider(self):
        spec = self.provider.identity()
        record = self.provider.turn("call", "session", context())
        with patch.object(Fixture, "identity", side_effect=AssertionError), \
                patch.object(Fixture, "validate", side_effect=AssertionError), \
                patch("subprocess.Popen", side_effect=AssertionError):
            validate_receipt(spec, record, "call", "session", context())
            with self.assertRaises(ValueError):
                validate_receipt(spec, dict(record, cost=0), "call", "session", context())
            with self.assertRaises(ValueError):
                validate_receipt(dict(spec, cost=0), record, "call", "session", context())
