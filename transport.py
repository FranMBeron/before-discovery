"""Bounded multi-turn fixture interface for a controller-owned serial journal.

A turn is one disposable CLI call with explicit public conversation state.
The grant and any retry belong to the journal. A transport exception produces
no trusted usage receipt and must leave that grant pending. Validation rebuilds
the wire and bill from recorded data, without starting a child or policy.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sys

from harness.jsonutil import check_json
from ledger import digest, file_digest
from planner_transport import PlannerError, PlannerTransport, Reply, parse_object
from preflight import _fields, _hash, _identifier, validate_settings


_ROOT = Path(__file__).resolve().parent
_PYTHON = Path(sys.executable).resolve()
_CLI = "transport_fixture.py"
_POLICY = "autonomy_fixture.py"
_PINS = {name: file_digest(_ROOT / name) for name in (_CLI, _POLICY)}
_STRATEGIES = ("survey", "partition")
_SCENARIOS = (None, "retry", "abstain", "unknown", "malformed", "alias", "fallback", "crash")
_PROMPT = 32768
_ANSWER = 4096
_WIRE = 65536
_BLOCK = 64
_WINDOW = (_PROMPT + _ANSWER) // _BLOCK


def _settings():
    return dict(provider="openai", revision="gpt-6.3-astra-2001-01-01", effort="high",
                tier="standard", context_window=_WINDOW, fallback=False, unobservable=[],
                sampling=dict(temperature=0, top_p=1.0, seed=42))


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _price(tokens):
    return 1 + (tokens + 255) // 256


def _environment(cwd):
    return dict(HOME=str(cwd), TMPDIR=str(cwd))


def trusted_child(exe, argv, cwd, env):
    """Allowlist for the offline export's subprocess audit hook."""
    try:
        base = Path(cwd)
        if (Path(exe) != _PYTHON or len(argv) != 4 or Path(argv[0]) != _PYTHON
                or argv[1] != "-ISB" or Path(argv[2]) != base / _CLI
                or env != _environment(base) or not base.is_absolute()
                or set(base.iterdir()) != {base / _CLI, base / _POLICY}):
            return False
        options = parse_object(argv[3])
        _fields(options, {"fault", "settings", "strategy", "request_sha256"})
        _hash(options["request_sha256"])
        return (options["fault"] in _SCENARIOS and options["strategy"] in _STRATEGIES
                and digest(options["settings"]) == digest(_settings())
                and all(not (base / name).is_symlink() and (base / name).is_file()
                        and file_digest(base / name) == _PINS[name]
                        for name in (_CLI, _POLICY)))
    except (OSError, TypeError, ValueError, RecursionError):
        return False


class _Process(PlannerTransport):
    """Reuse process-group cancellation, timeout and pipe bounds, never a live CLI."""

    def __init__(self, options, cancel):
        # Action semantics belong to the controller's registered tool schemas.
        schema = dict(type="object", required=["status"], additionalProperties=False,
                      properties=dict(status=dict(type="string", enum=["ok", "transient"])))
        super().__init__(_PYTHON, schema, enabled=True, timeout=5, max_bytes=_WIRE - _PROMPT,
                         cancel=cancel)
        self.options = options

    def _command(self, cwd):
        for name in (_CLI, _POLICY):
            with (Path(cwd) / name).open("xb") as target:
                target.write((_ROOT / name).read_bytes())
        args = [_PYTHON, "-ISB", Path(cwd) / _CLI, _encode(self.options).decode()]
        if not trusted_child(_PYTHON, args, cwd, _environment(cwd)):
            raise ValueError("unexpected fixture")
        return args, _environment(cwd)

    def _parse(self, output, max_tokens):
        wire = parse_object(output.decode())
        if not self.matches({"status": wire["status"]}) or _encode(wire) != output:
            raise ValueError("invalid fixture wire")
        return Reply(wire, wire["observed"], wire["usage"])


@dataclass(frozen=True)
class Fixture:
    """A trusted dependency, selected once per freeze. No command/path options."""
    strategy: str = "survey"

    def __post_init__(self):
        if self.strategy not in _STRATEGIES:
            raise ValueError("unregistered fixture strategy")

    def identity(self):
        return _identity(self.strategy)

    def turn(self, action_id, session, context, *, scenario=None, retry_of=None, cancel=None):
        """Return a verifiable bill, including on transient service failure."""
        prompt, options = _request(self.identity(), action_id, session, context, scenario, retry_of)
        try:
            wire = _Process(options, cancel).request(prompt.decode(), _WINDOW).proposal
        except PlannerError as exc:
            raise ValueError(str(exc)) from exc
        _fields(wire, {"status", "decision", "observed", "usage", "tokens", "cost"})
        receipt = dict(session=session, action_id=action_id, decision=wire["decision"],
                       status=wire["status"], tokens=wire["tokens"], cost=wire["cost"],
                       bytes=len(prompt) + len(_encode(wire)),
                       transport=dict(observed=wire["observed"], usage=wire["usage"],
                                      decision_sha256=digest(wire["decision"]), retry_of=retry_of))
        self.validate(receipt, action_id, session, context, scenario=scenario, retry_of=retry_of)
        return receipt

    def validate(self, receipt, action_id, session, context, *, scenario=None, retry_of=None):
        validate_receipt(self.identity(), receipt, action_id, session, context,
                         scenario=scenario, retry_of=retry_of)


def _identity(strategy):
    settings = _settings()
    validate_settings(settings)
    return dict(kind="offline-turns.v1", settings=settings, strategy=strategy,
                cli_sha256=_PINS[_CLI], policy_sha256=_PINS[_POLICY],
                max_prompt_bytes=_PROMPT, max_answer_bytes=_ANSWER, bytes=_WIRE,
                tariff=dict(bytes_per_token=_BLOCK, base_cost=1, tokens_per_cost_unit=256),
                tokens=_WINDOW, cost=_price(_WINDOW))


def validate_identity(spec):
    """Compare a proposed dependency against the locally trusted fixture pins."""
    check_json(spec)
    if (type(spec) is not dict or spec.get("strategy") not in _STRATEGIES
            or digest(spec) != digest(_identity(spec["strategy"]))):
        raise ValueError("fixture identity mismatch")


def _request(spec, action_id, session, context, scenario, retry_of):
    validate_identity(spec)
    for key in (action_id, session):
        _identifier(key)
        if len(key) > 256:
            raise ValueError("oversized turn identifier")
    if type(context) is not dict or type(context.get("turn")) is not int or context["turn"] < 0:
        raise ValueError("expected explicit conversation turn")
    check_json(context)
    prompt = _encode(context)
    if len(prompt) > _PROMPT:
        raise ValueError("context window exceeded")
    if scenario not in _SCENARIOS:
        raise ValueError("unknown fixture scenario")
    fault = scenario if context["turn"] == 0 else None
    if retry_of is not None:
        _identifier(retry_of)
        if fault != "retry" or retry_of == action_id or len(retry_of) > 256:
            raise ValueError("invalid retry scope")
        fault = None
    pin = digest(dict(provider=spec, action_id=action_id, session=session,
                      context_sha256=sha256(prompt).hexdigest(), scenario=scenario, retry_of=retry_of))
    return prompt, dict(settings=_settings(), request_sha256=pin, strategy=spec["strategy"], fault=fault)


def validate_receipt(spec, result, action_id, session, payload, *, scenario=None, retry_of=None):
    """Verify against the journal's original request and separately pinned receipt."""
    prompt, options = _request(spec, action_id, session, payload, scenario, retry_of)
    check_json(result)
    _fields(result, {"session", "action_id", "decision", "status", "tokens", "cost", "bytes", "transport"})
    decision = result["decision"]
    transient = options["fault"] == "retry"
    if (transient and decision is not None) or (not transient and type(decision) is not dict):
        raise ValueError("invalid turn decision")
    answer = dict(status="transient" if transient else "ok", decision=decision)
    size = len(_encode(answer))
    if size > _ANSWER:
        raise ValueError("response exceeds reserved context")
    usage = dict(input_tokens=(len(prompt) + _BLOCK - 1) // _BLOCK,
                 output_tokens=(size + _BLOCK - 1) // _BLOCK, cached_tokens=0, reasoning_tokens=0)
    tokens = usage["input_tokens"] + usage["output_tokens"]
    observed = dict(settings=spec["settings"], strategy=spec["strategy"],
                    request_sha256=options["request_sha256"], context_sha256=sha256(prompt).hexdigest(),
                    cli_sha256=spec["cli_sha256"], policy_sha256=spec["policy_sha256"])
    wire = dict(answer, observed=observed, usage=usage, tokens=tokens, cost=_price(tokens))
    expected = dict(answer, session=session, action_id=action_id, tokens=tokens, cost=_price(tokens),
                    bytes=len(prompt) + len(_encode(wire)),
                    transport=dict(observed=observed, usage=usage,
                                   decision_sha256=digest(decision), retry_of=retry_of))
    if digest(result) != digest(expected):
        raise ValueError("unverified fixture receipt")
