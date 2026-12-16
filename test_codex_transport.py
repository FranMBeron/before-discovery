"""Exercise the POSIX invocation boundary with a temporary fake CLI only."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from benchmark import preview
from codex_transport import CodexError, CodexTransport
from ledger import digest
from mock_provider import Provider
from test_preflight import fixture


SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["choice"],
    "properties": {"choice": {"type": "string", "enum": ["first", "second"]}},
}
USAGE = {"input_tokens": 11, "cached_input_tokens": 5, "output_tokens": 4}
SETTINGS = fixture()["model"]
MODEL = SETTINGS["revision"]
# Actual CLI output may omit some or all of this hypothetical metadata.
IDENTITY = dict(model=MODEL, model_provider="openai",
                model_reasoning_effort="high", service_tier="standard",
                context_window=8192, sampling=dict(temperature=0, top_p=1.0, seed=None),
                unobservable=["seed"], fallback=False, request_sha256="ECHO_REQUEST")


def events(text='{"choice":"first"}', *, identity=IDENTITY, usage=USAGE):
    return [
        dict(type="thread.started", thread_id="example", **identity),
        dict(type="turn.started"),
        dict(type="item.completed", item=dict(id="item_0", type="agent_message", text=text)),
        dict(type="turn.completed", usage=usage),
    ]


class TransportTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        env = patch.dict(os.environ, HOME=str(self.root), CODEX_HOME=str(self.root), TEST_SECRET="marker")
        env.start()
        self.addCleanup(env.stop)
        self.cli = self.root / "fake codex ;false"
        self.trace = self.root / "invocations"

    def fake(self, rows=None, *, before="", after=""):
        stream = "".join(json.dumps(row) + "\n" for row in (events() if rows is None else rows))
        self.cli.write_text(f"""#!{sys.executable} -S
import json, os, sys, time
from pathlib import Path
trace = Path({str(self.trace)!r})
{before}
record = [sys.argv[1:], sys.stdin.read(), os.getcwd(), json.loads(Path('schema.json').read_text()),
          os.getenv('CODEX_HOME'), 'TEST_SECRET' in os.environ]
with trace.open('a') as f:
    print(json.dumps(record), file=f)
sys.stdout.write({stream!r}.replace("ECHO_REQUEST", os.getenv("BD_REQUEST_SHA256", "")))
sys.stdout.flush()
{after}
""", encoding="utf-8")
        self.cli.chmod(0o700)

    def transport(self, schema=SCHEMA, **kwargs):
        defaults = dict(trial="trial", action="turn", campaign_sha256=digest("test"),
                        settings=SETTINGS)
        return CodexTransport(self.cli, schema, enabled=True, **{**defaults, **kwargs})

    def test_explicit_opt_in_and_bounds_before_dispatch(self):
        self.fake()
        for opt_in in (False, 1, "yes", None):
            with self.assertRaises((ValueError, CodexError)):
                CodexTransport(self.cli, SCHEMA, enabled=opt_in).propose("", 32)
        with self.assertRaises(CodexError):
            CodexTransport(self.cli, SCHEMA).propose("", 32)
        for args in ({"timeout": float("nan")}, {"timeout": True}, {"timeout": -1},
                     {"max_bytes": 0}, {"max_bytes": 2.5}):
            with self.assertRaises(ValueError):
                self.transport(**args)
        for context, tokens in (("é"*32769, 32), ("", True), ("", 0), (b"", 32)):
            with self.assertRaises(ValueError):
                self.transport().propose(context, tokens)
        self.assertFalse(self.trace.exists())

    def test_pins_stdin_and_ephemeral_working_directory(self):
        self.fake()
        path = self.root / "unexpected"
        context = f"--model other\n$(touch '{path}') π"
        provider: Provider = self.transport()
        self.assertEqual(provider.propose(context, 15), ({"choice": "first"}, 15))
        reply = self.transport(action="turn-2").request(context, 15)
        self.assertEqual(reply.usage, dict(input_tokens=11, cached_tokens=5,
                                         output_tokens=4, reasoning_tokens=None))
        shared = preview()["shared"]
        rows = [json.loads(row) for row in self.trace.read_text().splitlines()]
        self.assertEqual(len(rows), 2)
        self.assertNotEqual(rows[0][2], rows[1][2])
        for argv, prompt, cwd, schema, home, secret in rows:
            self.assertEqual((argv[0], argv[-1]), ("exec", "-"))
            self.assertEqual(argv[argv.index("--model")+1], shared["model"] + "-2001-01-01")
            self.assertEqual(argv[argv.index("--model")+1], SETTINGS["revision"])
            self.assertEqual(argv[argv.index("--sandbox")+1], "read-only")
            self.assertEqual(argv[argv.index("--output-schema")+1], "schema.json")
            for option in ("--json", "--strict-config", "--ephemeral", "--ignore-user-config",
                           "--ignore-rules", "--skip-git-repo-check", 'model_provider="openai"',
                           'model_reasoning_effort="' + shared["effort"] + '"',
                           'service_tier="' + shared["tier"] + '"',
                           'model_context_window=8192', 'temperature=0', 'top_p=1.0'):
                self.assertIn(option, argv)
            self.assertEqual([argv[i+1] for i, flag in enumerate(argv) if flag == "--disable"],
                             ["shell_tool", "multi_agent"])
            self.assertEqual(prompt, context)
            self.assertNotIn("--model other", str(argv))
            self.assertFalse(path.exists())
            self.assertFalse(Path(cwd).exists())
            self.assertEqual(schema, SCHEMA)
            self.assertEqual(home, str(self.root))
            self.assertFalse(secret)

    def failure(self, **kwargs):
        with self.assertRaises(CodexError) as caught:
            self.transport(**kwargs).propose("", 32)
        return caught.exception

    def test_no_retry_or_metadata_inference(self):
        self.fake(events(identity={}))
        error = self.failure()
        self.assertIsNone(error.observed["model"])
        self.assertEqual(error.usage["input_tokens"], 11)
        self.assertEqual(len(self.trace.read_text().splitlines()), 1)
        for override in ({"model": "different"}, {"model_provider": "other"},
                         {"service_tier": "fast"}, {"model_reasoning_effort": "low"},
                         {"fallback": True}, {"resolved_model": "other"}):
            rows = events()
            rows[-1].update(override)
            self.fake(rows)
            self.failure()

    def test_missing_invalid_and_excessive_usage(self):
        self.fake(events(usage=None))
        self.assertTrue(all(value is None for value in self.failure().usage.values()))
        for usage in ({"input_tokens": 11}, dict(USAGE, input_tokens=-1),
                      dict(USAGE, cached_input_tokens=12), dict(USAGE, output_tokens=True),
                      dict(USAGE, total_tokens=14), dict(USAGE, reasoning_output_tokens=5)):
            self.fake(events(usage=usage))
            self.failure()
        self.fake(events(usage=dict(USAGE, output_tokens=30)))
        self.assertEqual(self.failure().usage["output_tokens"], 30)

    def test_zero_totals_cannot_authorize_a_free_proposal(self):
        for sent, received in ((0, 0), (11, 0), (0, 4)):
            with self.subTest(sent=sent, received=received):
                self.fake(events(usage=dict(input_tokens=sent, output_tokens=received)))
                error = self.failure()
                self.assertEqual(error.usage["input_tokens"], sent or None)
                self.assertEqual(error.usage["output_tokens"], received or None)
        self.fake(events(usage=dict(USAGE, cached_input_tokens=0, reasoning_output_tokens=0)))
        self.assertEqual(self.transport().propose("", 15)[1], 15)

    def test_blank_thread_and_item_ids_preserve_usage_on_failure(self):
        for field in ("thread_id", "id"):
            with self.subTest(field=field):
                rows = events()
                obj = rows[0] if field == "thread_id" else rows[2]["item"]
                obj[field] = " \t\u2003"
                self.fake(rows)
                self.assertEqual(self.failure().usage["input_tokens"], 11)

    def test_rejects_malformed_and_nonconforming_answer_but_keeps_usage(self):
        for text in ('', '[]', '{}', '{"choice":"first","choice":"second"}',
                     '{"choice":"other"}', '{"choice":"first","x":1}',
                     '{"choice":NaN}', '{"choice":1e400}', '{"choice":true}'):
            self.fake(events(text))
            self.assertEqual(self.failure().usage["input_tokens"], 11)

    def test_optional_reasoning_item_and_structured_prediction(self):
        schema = dict(type="object", additionalProperties=False, required=["prediction", "refs"],
                      properties=dict(prediction=dict(type="number"),
                                      refs=dict(type="array", items=dict(type="string"))))
        rows = events('{"prediction":1.25,"refs":["example"]}',
                      usage=dict(USAGE, reasoning_output_tokens=3))
        rows.insert(2, dict(type="item.completed",
                            item=dict(type="reasoning", id="r", text="synthetic")))
        self.fake(rows)
        reply = self.transport(schema).request("", 15)
        self.assertEqual(reply.proposal, {"prediction": 1.25, "refs": ["example"]})
        self.assertEqual(reply.usage["reasoning_tokens"], 3)
        self.assertEqual(reply.tokens, 15)

    def test_unsupported_schema_never_dispatched(self):
        self.fake()
        for schema in (dict(SCHEMA, required=[]), dict(SCHEMA, additionalProperties=True),
                       dict(SCHEMA, properties={"choice": {"type": "string", "enum": "123"}}),
                       dict(SCHEMA, properties={"choice": {"type": "integer", "enum": [True]}})):
            with self.assertRaises(ValueError):
                self.transport(schema).request("", 15)
        self.assertFalse(self.trace.exists())

    def test_incomplete_or_unexpected_events(self):
        rows = events()
        for malformed in (rows[:-1], rows + rows, rows[:2] + rows[3:],
                          rows[:3] + [dict(type="turn.failed")],
                          [dict(type="error")] + rows,
                          rows[:2] + [dict(type="item.completed", item=dict(
                              type="command_execution", id="0"))] + rows[2:]):
            self.fake(malformed)
            self.failure()
        self.fake(after="sys.stdout.buffer.write(b'\\xff')")
        self.failure()

    def test_failure_does_not_expose_diagnostics(self):
        self.fake(after="print('example-secret', file=sys.stderr); sys.exit(1)")
        error = self.failure()
        self.assertNotIn("example-secret", str(error))
        self.assertEqual(error.usage["input_tokens"], 11)
        self.cli.unlink()
        self.failure()

    def test_stderr_warning_on_zero_exit_blocks_reply_without_retaining_text(self):
        self.fake(after="print('warning: fallback to example-secret', file=sys.stderr)")
        error = self.failure()
        self.assertNotIn("example-secret", repr(error))
        self.assertNotIn("example-secret", repr(vars(error)))
        self.assertEqual(error.usage, dict(input_tokens=11, output_tokens=4,
                                           cached_tokens=5, reasoning_tokens=None))
        self.assertEqual(len(self.trace.read_text().splitlines()), 1)
        self.fake(after="sys.stderr.write(' \\n\\t')")
        self.assertEqual(self.transport().propose("", 15)[1], 15)

    def test_total_output_bound_even_while_stdin_blocked(self):
        for channel in ("stdout", "stderr"):
            self.fake(before=f"sys.{channel}.buffer.write(b'x' * 2000000); time.sleep(5)")
            with self.assertRaisesRegex(CodexError, "output"):
                self.transport(max_bytes=1024, timeout=2).propose("x" * 65536, 32)

    def test_timeout_and_cancellation_also_kill_descendants(self):
        cancelled = threading.Event()
        cancelled.set()
        self.fake()
        self.failure(cancel=cancelled)
        self.assertFalse(self.trace.exists())
        started = self.root / "started"
        for reason in ("cancel", "timeout"):
            marker = self.root / reason
            self.fake(after=f"""
if os.fork() == 0:
    Path({str(started)!r}).touch()
    time.sleep(1.5)
    Path({str(marker)!r}).touch()
    os._exit(0)
time.sleep(5)
""")
            if reason == "cancel":
                class OnChildStart:
                    def is_set(self):
                        return started.exists()

                error = self.failure(timeout=5, cancel=OnChildStart())
            else:
                error = self.failure(timeout=1)
            self.assertIn(reason, str(error))
            self.assertTrue(started.exists())
            started.unlink()
        time.sleep(1.6)
        self.assertEqual(len(self.trace.read_text().splitlines()), 2)
        for reason in ("cancel", "timeout"):
            self.assertFalse((self.root / reason).exists())
