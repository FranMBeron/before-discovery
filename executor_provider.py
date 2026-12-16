"""Offline planning dependency for all arms. Only a disposable fixture can run.

The script supplies one answer, separate from the prompt. A session consists of
explicit controller contexts across ephemeral turns. Each turn needs its own
durable grant. The controller owns retry policy and the external receipt pin.
"""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from codex_transport import CodexError, CodexTransport
from harness.jsonutil import check_json
from ledger import digest
from preflight import _fields, _identifier

TOKENS = 15
COST = 2
_FAULTS = (None, "alias", "fallback", "unknown", "malformed", "session", "action", "partial", "crash", "busy")
_USAGE = dict(input_tokens=11, output_tokens=4, cached_tokens=5, reasoning_tokens=1)


# The executable contains no interpolated context or decision. Verify stdin
# against the caller's commitment and echo the actual flags from the CLI.
_SCRIPT = r'''
import hashlib, json, os, sys
with open("fixture.json") as stream:
    fixture = json.load(stream)
if hashlib.sha256(sys.stdin.buffer.read()).hexdigest() != fixture["stdin"]:
    sys.exit(1)
argv = sys.argv
config = {}
for i, arg in enumerate(argv):
    if arg == "-c":
        key, raw = argv[i + 1].split("=", 1)
        config[key] = json.loads(raw)
rows = fixture["rows"]
start = rows[0]
start.update(model=argv[argv.index("--model") + 1],
             model_provider=config["model_provider"],
             model_reasoning_effort=config["model_reasoning_effort"],
             service_tier=config["service_tier"],
             context_window=config["model_context_window"],
             sampling={k: config[k] for k in ("temperature", "top_p", "seed")},
             request_sha256=os.environ["BD_REQUEST_SHA256"])
fault = fixture["fault"]
if fault == "crash":
    os._exit(73)
elif fault == "busy":
    # The turn completed and was billed, but produced no actionable plan.
    rows[2]["item"]["text"] = '{"op":"retry","value":0}'
elif fault == "alias":
    start["model"] = "gpt-6.3-astra"
elif fault == "fallback":
    start["fallback"] = True
elif fault == "session":
    start["thread_id"] += "-other"
elif fault == "action":
    rows[2]["item"]["id"] += "-other"
elif fault == "unknown":
    rows[-1]["usage"] = None
elif fault == "malformed":
    rows[-1]["usage"]["total_tokens"] = True
elif fault == "partial":
    del rows[-1]["usage"]["cached_input_tokens"]
for row in rows:
    print(json.dumps(row, sort_keys=True, separators=(",", ":")))
'''


_INTERPRETER = Path(sys.executable).resolve()


def _script():
    return (f"#!{_INTERPRETER} -IS\n" + _SCRIPT).encode()


def identity():
    """Invented revision, token breakdown and per-turn tariff in fixture units."""
    settings = dict(provider="openai", revision="gpt-6.3-astra-2001-01-01",
                    effort="high", tier="standard", context_window=8192,
                    sampling=dict(temperature=0, top_p=1.0, seed=42),
                    unobservable=[], fallback=False)
    schema = dict(type="object", additionalProperties=False, required=["op", "value"],
                  properties=dict(
                      op=dict(type="string", enum=["edit", "read", "test", "raw", "stack",
                                                   "submit", "retry", "abstain", "continue"]),
                      value=dict(type="integer", enum=[-4, -2, 0, 1, 2, 4])))
    return dict(kind="offline-codex-fixture.v1", settings=settings, schema=schema,
                cli_sha256=sha256(_script()).hexdigest(), tokens=TOKENS,
                usage=_USAGE.copy(), cost=COST)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _prompt(action_id, session, context):
    for key in (session, action_id):
        _identifier(key)
        if len(key) > 256:
            raise ValueError("oversized planning identifier")
    if type(context) is not dict:
        raise ValueError("expected structured context")
    check_json(context)
    return _json(dict(session=session, action_id=action_id, context=context))


def _events(action_id, session, decision, observed):
    return [dict(type="thread.started", thread_id=session, **observed),
            dict(type="turn.started"),
            dict(type="item.completed", item=dict(id=action_id, type="agent_message",
                                                  text=_json(decision))),
            dict(type="turn.completed", usage=dict(
                input_tokens=_USAGE["input_tokens"], output_tokens=_USAGE["output_tokens"],
                cached_input_tokens=_USAGE["cached_tokens"],
                reasoning_output_tokens=_USAGE["reasoning_tokens"], total_tokens=TOKENS))]


def _wire(*args):
    return "".join(_json(row) + "\n" for row in _events(*args)).encode()


class _Fixture(CodexTransport):
    """Keep the standard command, parser and process limits. Strip ambient state."""

    def _command(self, cwd):
        args, env = super()._command(cwd)
        Path(cwd, "fixture.json").write_text(_json(self.fixture), encoding="ascii")
        # Invoke the pinned shebang explicitly. Isolated mode keeps site and
        # local imports out of the fixture, including on paths with spaces.
        return [_INTERPRETER, "-IS", *args], dict(
            HOME=cwd, CODEX_HOME=cwd, BD_REQUEST_SHA256=env["BD_REQUEST_SHA256"])

    def _parse(self, output, max_tokens):
        reply = super()._parse(output, max_tokens)
        # The base transport accepts any nonempty thread/item ID and allows
        # unknown usage subsets. This fixture requires exact evidence for both.
        if output != _wire(self.action_id, self.session, reply.proposal, reply.observed):
            raise CodexError("unexpected session, action or usage", reply.observed, reply.usage)
        self.output_size = len(output)
        return reply


def _pins(action_id, session):
    spec = identity()
    return dict(schema=spec["schema"], settings=spec["settings"], trial=session,
                action=action_id, campaign_sha256=digest(spec), cli_sha256=spec["cli_sha256"],
                token_ceiling=TOKENS)


def plan(action_id, session, context, decision, fault=None, cancel=None):
    """Dispatch once. Invalid or interrupted turns raise ValueError, never retry."""
    prompt = _prompt(action_id, session, context)
    check_json(decision)
    if fault not in _FAULTS:
        raise ValueError("unknown fixture fault")
    with TemporaryDirectory() as directory:
        executable = Path(directory, "fake-codex")
        executable.write_bytes(_script())
        executable.chmod(0o500)
        cli = _Fixture(executable, **_pins(action_id, session), enabled=True, timeout=5,
                       cancel=cancel, max_bytes=16384)
        if not cli.matches(decision):
            raise ValueError("invalid scripted decision")
        cli.action_id, cli.session = action_id, session
        cli.fixture = dict(stdin=sha256(prompt.encode()).hexdigest(), fault=fault,
                           rows=_events(action_id, session, decision,
                                        dict(unobservable=[], fallback=False)))
        try:
            reply = cli.request(prompt, TOKENS)
        except CodexError as exc:
            raise ValueError(str(exc)) from exc
    return dict(decision=reply.proposal, session=session, action_id=action_id,
                status="transient" if reply.proposal["op"] == "retry" else "ok",
                transport=reply.receipt, tokens=reply.tokens, cost=COST,
                bytes=len(prompt.encode()) + cli.output_size)


def validate(receipt, action_id, session, context):
    """Check scope, measurement and proposal offline after checking external custody."""
    prompt = _prompt(action_id, session, context)
    check_json(receipt)
    _fields(receipt, {"decision", "session", "action_id", "transport", "tokens", "cost", "bytes", "status"})
    transport, decision = receipt["transport"], receipt["decision"]
    cli = CodexTransport("/disabled", **_pins(action_id, session))
    cli.verify(transport, digest(transport), prompt, TOKENS, decision)
    wire = _wire(action_id, session, decision, transport["observed"])
    expected = dict(decision=decision, session=session, action_id=action_id,
                    status="transient" if decision["op"] == "retry" else "ok",
                    transport=dict(transport, usage=_USAGE), tokens=TOKENS,
                    cost=COST, bytes=len(prompt.encode()) + len(wire))
    if digest(receipt) != digest(expected):
        raise ValueError("provider receipt mismatch")


def turn(action_id, session, context, *, choose, scenario, retry, cancel):
    """Default injectable planner. The directive is never inserted into source."""
    from executor_policy import scripted
    decision = scripted(context, choose, scenario)
    fault = None
    if context["turn"] == 1:
        if scenario in ("alias", "fallback", "unknown", "malformed", "crash"):
            fault = scenario
        elif scenario == "retry" and not retry:
            fault = "busy"
    return plan(action_id, session, context, decision, fault=fault, cancel=cancel)
