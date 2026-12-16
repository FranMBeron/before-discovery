"""Opt-in, single-turn POSIX planner transport. No workflow enables this.

This is not the A/B/C coding environment or an isolation mechanism. Read-only
mode alone cannot exclude tool use. Reject non-planning events, require an
external sandbox, and leave live verification to a separately authorized
operator. Local help describes the CLI flags, not the JSONL metadata or which
legacy config values the service will honor. Missing evidence blocks use.
"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import tempfile
import time

from harness.jsonutil import check_json


_REQUESTED = {"model": "gpt-6.3-astra", "model_provider": "openai",
              "model_reasoning_effort": "high", "service_tier": "standard"}
_TOKENS = {"input_tokens": "input_tokens", "output_tokens": "output_tokens",
           "cached_input_tokens": "cached_tokens", "reasoning_output_tokens": "reasoning_tokens"}


class CodexError(RuntimeError):
    """No usable proposal. Unknown cost needs reconciliation, never a free retry."""

    def __init__(self, reason, observed=None, usage=None):
        super().__init__(reason)
        self.observed = observed or dict.fromkeys(_REQUESTED)
        self.usage = usage or dict.fromkeys(_TOKENS.values())


@dataclass(frozen=True)
class Reply:
    proposal: dict
    observed: dict
    usage: dict

    @property
    def tokens(self):
        return self.usage["input_tokens"] + self.usage["output_tokens"]


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate field")
    return obj


def _integer(text):
    if len(text) > 128:
        raise ValueError("integer too large")
    return int(text)


def _object(text):
    obj = json.loads(text, object_pairs_hook=_unique, parse_int=_integer)
    check_json(obj)
    if type(obj) is not dict:
        raise ValueError("expected JSON object")
    return obj


def _validator(schema):
    """Compile a closed subset before dispatch. Domains own action semantics."""
    if type(schema) is not dict or type(schema.get("type")) is not str:
        raise ValueError("invalid schema")
    kind = schema["type"]
    if kind == "object":
        properties = schema.get("properties")
        required = schema.get("required")
        if (schema.keys() != {"type", "properties", "required", "additionalProperties"}
                or schema["additionalProperties"] is not False or type(properties) is not dict
                or type(required) is not list or not all(type(key) is str for key in required)
                or set(required) != properties.keys() or len(required) != len(properties)):
            raise ValueError("expected a closed object schema")
        fields = {k: _validator(v) for k, v in properties.items()}
        return lambda v: (type(v) is dict and v.keys() == fields.keys()
                          and all(test(v[k]) for k, test in fields.items()))
    if kind == "array" and schema.keys() == {"type", "items"}:
        test = _validator(schema["items"])
        return lambda v: type(v) is list and all(test(item) for item in v)
    types = {"string": (str,), "integer": (int,), "number": (float, int),
             "boolean": (bool,), "null": (type(None),)}
    if kind not in types or schema.keys() - {"type", "enum"}:
        raise ValueError("unsupported schema")
    if "enum" in schema:
        values = schema["enum"]
        if type(values) is not list or not values or any(type(v) not in types[kind] for v in values):
            raise ValueError("invalid enum")
        return lambda v: type(v) in types[kind] and v in values
    return lambda v: type(v) in types[kind]


def _usage(raw):
    if raw is None:
        return dict.fromkeys(_TOKENS.values())
    if type(raw) is not dict or raw.keys() - (_TOKENS.keys() | {"total_tokens"}):
        raise ValueError("unexpected usage")
    if any(x is not None and (type(x) is not int or x < 0) for x in raw.values()):
        raise ValueError("invalid token count")
    usage = {name: raw.get(field) for field, name in _TOKENS.items()}
    # A structured turn requires input and output. Treat impossible zero
    # totals as unknown, retaining other measurements for reconciliation.
    for name in ("input_tokens", "output_tokens"):
        if usage[name] == 0:
            usage[name] = None
    for subset, total in (("cached_tokens", "input_tokens"), ("reasoning_tokens", "output_tokens")):
        if None not in (usage[subset], usage[total]) and usage[subset] > usage[total]:
            raise ValueError("invalid token subset")
    if (raw.get("total_tokens") is not None
            and None not in (usage["input_tokens"], usage["output_tokens"])
            and raw["total_tokens"] != usage["input_tokens"] + usage["output_tokens"]):
        raise ValueError("inconsistent token total")
    return usage


def _parse(output, matches, max_tokens):
    # Accept exactly one new thread and turn. Do not select the last message
    # from multiple attempts, a tool transcript or a partially failed turn.
    if output.count(b"\n") > 32:
        raise ValueError("too many events")
    rows = [_object(line.decode("utf-8")) for line in output.split(b"\n") if line.strip()]
    kinds = [r["type"] for r in rows]
    if (len(rows) < 3 or kinds[:2] != ["thread.started", "turn.started"]
            or kinds[-1] != "turn.completed"
            or any(kind not in ("item.started", "item.completed") for kind in kinds[2:-1])):
        raise ValueError("unexpected event sequence")
    usage = _usage(rows[-1].get("usage"))
    observed = dict.fromkeys(_REQUESTED)
    fields = {"thread.started": {"thread_id"}, "turn.started": set(),
              "item.completed": {"item"}, "turn.completed": {"usage"}}
    for row in rows:
        if row["type"] not in fields:
            raise CodexError("unexpected item event", observed, usage)
        if row.keys() - fields[row["type"]] - {"type"} - _REQUESTED.keys():
            raise CodexError("unexpected event metadata", observed, usage)
        for key, expected in _REQUESTED.items():
            if key in row:
                if row[key] != expected:
                    observed[key] = None
                    raise CodexError("provider or model setting mismatch", observed, usage)
                observed[key] = row[key]
    if len(rows) == 3:
        raise CodexError("missing structured answer", observed, usage)
    if None in observed.values():
        raise CodexError("unverified model settings", observed, usage)
    if None in (usage["input_tokens"], usage["output_tokens"]):
        raise CodexError("unverified usage", observed, usage)
    if usage["input_tokens"] + usage["output_tokens"] > max_tokens:
        raise CodexError("token allowance exceeded", observed, usage)
    try:
        if type(rows[0]["thread_id"]) is not str or not rows[0]["thread_id"].strip():
            raise ValueError("invalid thread")
        seen = set()
        for row in rows[2:-1]:
            item = row["item"]
            kind = "agent_message" if row is rows[-2] else "reasoning"
            if (type(item) is not dict or item.keys() != {"id", "type", "text"}
                    or item["type"] != kind or type(item["id"]) is not str
                    or not item["id"].strip() or item["id"] in seen or type(item["text"]) is not str):
                raise ValueError("invalid agent message")
            seen.add(item["id"])
        proposal = _object(rows[-2]["item"]["text"])
        if matches(proposal):
            return Reply(proposal, observed, usage)
    except (TypeError, KeyError, ValueError, RecursionError):
        pass
    raise CodexError("invalid structured answer", observed, usage)


def _check(deadline, cancel):
    if cancel is not None and cancel.is_set():
        raise CodexError("cancelled")
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise CodexError("timeout")
    return min(remaining, 0.05)


def _exchange(proc, context, deadline, cancel, max_bytes):
    """Bound combined output even when stdin stalls or stderr floods."""
    output = bytearray()
    diagnostic = False
    complete = False
    with selectors.DefaultSelector() as poll:
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            os.set_blocking(pipe.fileno(), False)
            poll.register(pipe, selectors.EVENT_WRITE if pipe is proc.stdin else selectors.EVENT_READ)
        while poll.get_map():
            try:
                interval = _check(deadline, cancel)
            except CodexError as exc:
                if complete:
                    return bytes(output), diagnostic, str(exc)
                raise
            for key, _ in poll.select(interval):
                pipe = key.fileobj
                if pipe is proc.stdin:
                    if context:
                        context = context[os.write(key.fd, context):]
                    if not context:
                        poll.unregister(pipe)
                        pipe.close()
                    continue
                chunk = os.read(key.fd, min(16384, max_bytes + 1))
                if not chunk:
                    poll.unregister(pipe)
                    if pipe is proc.stdout:
                        complete = True
                max_bytes -= len(chunk)
                if pipe is proc.stderr:
                    # A warning may signal fallback. Keep only its presence
                    # and drain stdout for any usable token measurements.
                    diagnostic = diagnostic or bool(chunk.strip())
                    del chunk
                if max_bytes < 0:
                    if complete and pipe is proc.stderr:
                        return bytes(output), diagnostic, "output limit exceeded"
                    raise CodexError("output limit exceeded")
                if pipe is proc.stdout:
                    output.extend(chunk)
    return bytes(output), diagnostic, None


def _wait(proc, deadline, cancel):
    while proc.poll() is None:
        try:
            proc.wait(timeout=_check(deadline, cancel))
        except subprocess.TimeoutExpired:
            continue
    _check(deadline, cancel)


class CodexTransport:
    """Planner compatible with mock_provider.Provider, disabled by default.

    Supply a trusted absolute executable and a closed proposal schema. The
    token allowance is checked on the returned receipt. It cannot prevent
    provider spending. A dated revision and hard limits remain external gates.
    """

    def __init__(self, executable, schema, *, enabled=False, timeout=60, max_bytes=2**20, cancel=None):
        self.executable = Path(executable)
        if not self.executable.is_absolute():
            raise ValueError("expected absolute executable")
        if (type(timeout) not in (int, float) or not 0 < timeout <= 3600
                or type(max_bytes) is not int or not 0 < max_bytes <= 2**24):
            raise ValueError("invalid transport limits")
        check_json(schema)
        if type(schema) is not dict or schema.get("type") != "object":
            raise ValueError("expected object schema")
        self.schema = json.dumps(schema, allow_nan=False)
        self.matches = _validator(json.loads(self.schema))
        self.enabled = enabled is True
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.cancel = cancel

    def propose(self, context: str, max_tokens: int) -> tuple[dict, int]:
        reply = self.request(context, max_tokens)
        return reply.proposal, reply.tokens

    def request(self, context: str, max_tokens: int) -> Reply:
        if self.enabled is not True:
            raise CodexError("transport disabled")
        if (type(max_tokens) is not int or max_tokens <= 0 or type(context) is not str
                or len(context) > 65536 or len(context.encode("utf-8")) > 65536):
            raise ValueError("invalid context or token allowance")
        deadline = time.monotonic() + self.timeout
        _check(deadline, self.cancel)
        args = [self.executable, "exec", "--model", _REQUESTED["model"], "--strict-config",
                "--json", "--ephemeral", "--ignore-user-config", "--ignore-rules",
                "--disable", "shell_tool", "--disable", "multi_agent",
                "--sandbox", "read-only", "--skip-git-repo-check", "--output-schema", "schema.json"]
        for key, value in _REQUESTED.items():
            if key != "model":
                args.extend(["-c", key + "=" + json.dumps(value)])
        args.extend(["-c", 'approval_policy="never"', "-c", 'web_search="disabled"', "-"])
        # CLI handles its existing login. Never inspect credentials or forward
        # ambient tokens, provider redirects, or additional CLI configuration.
        env = {k: os.environ[k] for k in ("HOME", "CODEX_HOME", "PATH") if k in os.environ}
        try:
            with tempfile.TemporaryDirectory() as cwd:
                Path(cwd, "schema.json").write_text(self.schema, encoding="utf-8")
                _check(deadline, self.cancel)
                with subprocess.Popen(args, cwd=cwd, env=env, start_new_session=True,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, bufsize=0) as proc:
                    try:
                        output, diagnostic, aborted = _exchange(
                            proc, context.encode("utf-8"), deadline, self.cancel, self.max_bytes)
                        if not aborted:
                            try:
                                _wait(proc, deadline, self.cancel)
                            except CodexError as error:
                                aborted = str(error)
                    finally:
                        # The leader may have exited while descendants hold pipes.
                        proc.poll()
                        try:
                            os.killpg(proc.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
            # A closed stdout can supply an unambiguous usage receipt even
            # if stderr or process exit stalls. Never publish an aborted turn.
            try:
                reply = _parse(output, self.matches, max_tokens)
            except CodexError as exc:
                if not aborted:
                    try:
                        _check(deadline, self.cancel)
                    except CodexError as late:
                        aborted = str(late)
                if aborted:
                    raise CodexError(aborted, exc.observed, exc.usage) from None
                raise
            except (ValueError, TypeError, KeyError, RecursionError):
                if aborted:
                    raise CodexError(aborted) from None
                raise
            if aborted:
                raise CodexError(aborted, reply.observed, reply.usage)
            if proc.returncode:
                raise CodexError("CLI failed", reply.observed, reply.usage)
            if diagnostic:
                raise CodexError("unexpected CLI diagnostic", reply.observed, reply.usage)
            try:
                _check(deadline, self.cancel)
            except CodexError as exc:
                raise CodexError(str(exc), reply.observed, reply.usage) from None
            return reply
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            # Do not expose process output, argument values or parser excerpts.
            pass
        raise CodexError("invalid transport or event stream")
