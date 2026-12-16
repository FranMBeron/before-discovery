"""All invocations use a synthetic executable with an empty temporary home."""
import json
import os
from pathlib import Path
import sys
import tempfile
from threading import Event
from time import monotonic
import unittest
from unittest.mock import patch

from benchmark import preview
from claude_transport import ClaudeError, ClaudeTransport
from harness.planning import Policy
from harness.runtime import Runtime
from ledger import digest
from mock_provider import Provider
from sky_task import SkyDomain
from synthetic_sky import make_scene, sky_tools
from test_codex_runtime import ACTION
from test_codex_transport import SCHEMA


MODEL = "claude-fixture-1"
USAGE = dict(input_tokens=4, cache_read_input_tokens=5, cache_creation_input_tokens=2,
             output_tokens=4, server_tool_use={"web_search_requests": 0})
DETAIL = dict(inputTokens=4, cacheReadInputTokens=5, cacheCreationInputTokens=2,
              outputTokens=4, thinkingTokens=2, webSearchRequests=0, provider="anthropic")
KNOWN = dict(input_tokens=11, output_tokens=4, cached_tokens=5, reasoning_tokens=2)


def result(**changes):
    return {**dict(type="result", subtype="success", session_id="fresh", num_turns=1,
                   is_error=False, permission_denials=[], usage=USAGE, modelUsage={MODEL: DETAIL},
                   structured_output={"choice": "first"}, result="ignore private free text"), **changes}


class ClaudeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.trace = self.root / "trace"
        self.cli = self.root / "fake claude ;false"
        env = patch.dict(os.environ, HOME=str(self.root), ANTHROPIC_API_KEY="secret",
                         ANTHROPIC_BASE_URL="private", CLAUDE_CODE_USE_BEDROCK="1")
        env.start()
        self.addCleanup(env.stop)

    def fake(self, row, after=""):
        stream = row if type(row) is str else json.dumps(row)
        self.cli.write_text(f"""#!{sys.executable} -S
import json, os, sys, time
with open({str(self.trace)!r}, 'a') as f:
    print(json.dumps([sys.argv[1:], sys.stdin.read(), os.getcwd(), list(os.environ)]), file=f)
print({stream!r}, flush=True)
{after}
""", encoding="utf-8")
        self.cli.chmod(0o700)

    def provider(self, schema=SCHEMA, **options):
        return ClaudeTransport(self.cli, schema, model=MODEL, enabled=True, **options)

    def failure(self, row, after="", **options):
        self.fake(row, after)
        with self.assertRaises(ClaudeError) as caught:
            self.provider(**options).request("test", 15)
        error = caught.exception
        self.assertNotIn("private", repr(error) + repr(vars(error)))
        return error

    def test_disabled_by_default_and_no_implicit_selection(self):
        self.fake(result())
        with self.assertRaisesRegex(ClaudeError, "disabled"):
            ClaudeTransport(self.cli, SCHEMA, model=MODEL).propose("test", 15)
        for enabled in (1, "true", None):
            with self.assertRaises(ClaudeError):
                ClaudeTransport(self.cli, SCHEMA, model=MODEL, enabled=enabled).propose("test", 15)
        for model in ("sonnet", "claude-sonnet", "claude-1-latest", "--model", "claude-1 a", None):
            with self.assertRaises(ValueError):
                ClaudeTransport(self.cli, SCHEMA, model=model, enabled=True)
        with self.assertRaises(ValueError):
            self.provider(dict(SCHEMA, additionalProperties=True))
        with self.assertRaises(ValueError):
            self.provider().propose("π" * 32769, 15)
        self.assertEqual(preview()["shared"]["model"], "gpt-6.3-astra")
        self.assertFalse(self.trace.exists())

    def test_ephemeral_structured_planner_and_cache_accounting(self):
        self.fake(result())
        provider: Provider = self.provider()
        prompt = "--resume private\n$(exit 3) π"
        self.assertEqual(provider.propose(prompt, 15), ({"choice": "first"}, 15))
        reply = provider.request(prompt, 15)
        self.assertEqual(reply.usage, KNOWN)
        self.assertEqual(reply.observed, dict(model=MODEL, model_provider="anthropic"))
        calls = [json.loads(s) for s in self.trace.read_text().splitlines()]
        self.assertEqual(len(calls), 2)
        self.assertNotEqual(calls[0][2], calls[1][2])
        for args, context, cwd, env in calls:
            self.assertEqual(context, prompt)
            self.assertNotIn("private", str(args))
            self.assertFalse(Path(cwd).exists())
            self.assertFalse(any(k.startswith(("CLAUDE", "ANTHROPIC")) for k in env))
            for key in ("--print", "--safe-mode", "--no-session-persistence",
                        "--disable-slash-commands", "--strict-mcp-config"):
                self.assertIn(key, args)
            for key, value in (("--model", MODEL), ("--tools", ""), ("--permission-mode", "dontAsk"),
                               ("--output-format", "json"), ("--mcp-config", '{"mcpServers":{}}')):
                self.assertEqual(args[args.index(key) + 1], value)
            self.assertEqual(json.loads(args[args.index("--json-schema") + 1]), SCHEMA)

    def test_reject_fallback_and_ambiguous_identity(self):
        for models in ({}, None, {"other": DETAIL}, {MODEL: DETAIL, "other": DETAIL},
                       {MODEL: dict(DETAIL, canonicalModel="other")},
                       {MODEL: dict(DETAIL, provider="other")}, {MODEL: None}):
            error = self.failure(result(modelUsage=models))
            self.assertIsNone(error.observed["model"])
            self.assertEqual(error.usage["input_tokens"], 11)
        self.failure(result(fallback=True))
        self.failure(result(model="other"))

    def test_no_free_text_fallback_or_activity_on_failed_result(self):
        for changes in (dict(structured_output=None, result='{"choice":"first"}'),
                        dict(structured_output={"choice": "first", "unexpected": True}),
                        dict(structured_output={"choice": "invalid"}), dict(session_id=" "),
                        dict(num_turns=True), dict(permission_denials=[{}]), dict(is_error=True),
                        dict(subtype="error_max_structured_output_retries"),
                        dict(deferred_tool_use={"name": "Read"}),
                        dict(usage=dict(USAGE, server_tool_use={"web_search_requests": 1})),
                        dict(usage=dict(USAGE, server_tool_use="private"))):
            with self.subTest(changes=changes):
                self.assertEqual(self.failure(result(**changes)).usage, KNOWN)

    def test_untrustworthy_receipts_are_never_billed_as_zero(self):
        data = json.dumps(result())
        for row in (data + data, data[:-1], data.replace('"first"', '"first", "choice": "second"'),
                    result(usage=dict(USAGE, input_tokens=True)), result(usage=dict(USAGE, output_tokens=-1)),
                    result(usage=dict(USAGE, cache_creation_input_tokens=0)),
                    result(modelUsage={MODEL: dict(DETAIL, thinkingTokens=5)})):
            self.assertTrue(all(n is None for n in self.failure(row).usage.values()))

    def test_overrun_warning_and_nonzero_exit_preserve_usage(self):
        for after in ("print('private', file=sys.stderr)", "sys.exit(1)"):
            self.assertEqual(self.failure(result(), after).usage, KNOWN)
        self.fake(result())
        with self.assertRaisesRegex(ClaudeError, "allowance") as caught:
            self.provider().request("test", 14)
        self.assertEqual(caught.exception.usage, KNOWN)
        self.assertEqual(len(self.trace.read_text().splitlines()), 3)

    def test_cancellation_timeout_and_output_limits(self):
        event = Event()
        event.set()
        self.assertIn("cancelled", str(self.failure(result(), cancel=event)))
        self.assertFalse(self.trace.exists())
        # Exercise a real one-second wait after EOF. Scheduling the fake
        # interpreter under load must not turn this into a pre-receipt test.
        wait = ClaudeTransport._wait

        def wait_after_eof(transport, proc, deadline):
            self.assertEqual(deadline, 1)
            start = monotonic()
            clock.monotonic.side_effect = lambda: monotonic() - start
            return wait(transport, proc, deadline)

        with patch("planner_transport.time") as clock, patch.object(
                ClaudeTransport, "_wait", wait_after_eof):
            clock.monotonic.return_value = 0
            error = self.failure(result(), "os.close(1); os.close(2); time.sleep(10)", timeout=1)
        self.assertIn("timeout", str(error))
        self.assertEqual(error.usage, KNOWN)
        self.assertEqual(len(self.trace.read_text().splitlines()), 1)
        self.assertIn("output limit", str(self.failure(result(), max_bytes=64)))

    def test_timeout_before_output_keeps_usage_unknown(self):
        self.fake(result())
        with patch("planner_transport.time") as clock:
            clock.monotonic.side_effect = [0, 0, 0, 1]
            with self.assertRaisesRegex(ClaudeError, "timeout") as caught:
                self.provider(timeout=1).request("test", 15)
        self.assertEqual(caught.exception.usage, dict.fromkeys(KNOWN))

    def test_runtime_checkpoint_tool_and_replay_without_redispatch(self):
        tools = sky_tools(make_scene(113, size=29, frames=6, dx=4, flux=35.))
        path = self.root / "checkpoint"

        def runtime(resume=False):
            return Runtime(path, "fixture", digest([MODEL, ACTION]), tools, 50,
                           Policy(3, 4096, 20), resume=resume, domain=SkyDomain())

        action = dict(name="stack.v1", prediction={"unit": "adu", "min_snr": 15.0},
                      arguments=dict(input_sha256=tools.input_sha256, dx=4, dy=0),
                      refs=[], max_tokens=1, stop="always")
        self.fake(result(structured_output=action))
        request = runtime().reserve_next()
        proposal, used = self.provider(ACTION).propose(json.dumps(request.payload), request.tokens)
        self.assertEqual(proposal, action)
        self.assertTrue(runtime(True).submit(request.action, used, proposal))
        self.assertFalse(runtime(True).submit(request.action, used, proposal))
        self.assertTrue(runtime(True).prepare_next())
        self.assertTrue(runtime(True).execute_prepared())
        replay = runtime(True)
        self.assertEqual((replay.status, replay.remaining), ("complete", 35))
        self.assertFalse(replay.execute_prepared())
        self.assertEqual(len(self.trace.read_text().splitlines()), 1)

    def test_unknown_cache_usage_blocks_redispatch_after_restart(self):
        tools = sky_tools(make_scene(113, size=29, frames=6, dx=4, flux=35.))
        args = (self.root / "checkpoint", "fixture", digest([MODEL, ACTION]), tools, 50,
                Policy(3, 4096, 20))
        request = Runtime(*args, domain=SkyDomain()).reserve_next()
        self.fake(result(usage={"input_tokens": 4, "output_tokens": 4}, modelUsage={MODEL: {}}))
        with self.assertRaises(ClaudeError) as caught:
            self.provider(ACTION).propose(json.dumps(request.payload), request.tokens)
        self.assertIsNone(caught.exception.usage["input_tokens"])
        self.assertEqual(caught.exception.usage["output_tokens"], 4)
        replay = Runtime(*args, domain=SkyDomain(), resume=True)
        self.assertEqual((replay.status, replay.remaining), ("pending", 30))
        self.assertIsNone(replay.reserve_next())
        self.assertEqual(len(self.trace.read_text().splitlines()), 1)
