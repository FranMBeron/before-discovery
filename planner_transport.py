"""Bounded, opt-in POSIX process and closed JSON contract for planner CLIs."""
from abc import ABC, abstractmethod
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


class PlannerError(RuntimeError):
    """Unknown token counts require reconciliation before redispatch."""

    identity = ()

    def __init__(self, reason, observed=None, usage=None):
        super().__init__(reason)
        self.observed = observed or dict.fromkeys(self.identity)
        self.usage = usage or dict.fromkeys(
            ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens"))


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


def parse_object(text):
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
        if schema.keys() == {"type", "oneOf"}:
            # Keep every branch a closed object. Exactly one must match.
            branches = schema["oneOf"]
            if (type(branches) is not list or not 2 <= len(branches) <= 16
                    or any(type(b) is not dict or b.get("type") != "object"
                           or "oneOf" in b for b in branches)):
                raise ValueError("expected closed object alternatives")
            checks = [_validator(b) for b in branches]
            return lambda v: sum(test(v) for test in checks) == 1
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


class PlannerTransport(ABC):
    """One invocation per proposal. Receipt checks cannot enforce live spending."""

    error = PlannerError

    @abstractmethod
    def _command(self, cwd):
        """Return arguments and an explicit environment in a fresh directory."""

    @abstractmethod
    def _parse(self, output, max_tokens) -> Reply:
        """Validate provider identity, usage and proposal, or raise self.error."""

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

    def _validate_request(self, context, max_tokens):
        if self.enabled is not True:
            raise self.error("transport disabled")
        self._validate_context(context, max_tokens)

    @staticmethod
    def _validate_context(context, max_tokens):
        if (type(max_tokens) is not int or max_tokens <= 0 or type(context) is not str
                or len(context) > 65536 or len(context.encode("utf-8")) > 65536):
            raise ValueError("invalid context or token allowance")

    def request(self, context: str, max_tokens: int) -> Reply:
        self._validate_request(context, max_tokens)
        deadline = time.monotonic() + self.timeout
        self._check(deadline)
        try:
            with tempfile.TemporaryDirectory() as cwd:
                args, env = self._command(cwd)
                self._check(deadline)
                with subprocess.Popen(args, cwd=cwd, env=env, start_new_session=True,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, bufsize=0) as proc:
                    try:
                        output, diagnostic, aborted = self._exchange(
                            proc, context.encode("utf-8"), deadline)
                        if not aborted:
                            try:
                                self._wait(proc, deadline)
                            except self.error as error:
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
                reply = self._parse(output, max_tokens)
            except self.error as exc:
                if not aborted:
                    try:
                        self._check(deadline)
                    except self.error as late:
                        aborted = str(late)
                if aborted:
                    raise self.error(aborted, exc.observed, exc.usage) from None
                raise
            except (ValueError, TypeError, KeyError, RecursionError):
                if aborted:
                    raise self.error(aborted) from None
                raise
            if aborted:
                raise self.error(aborted, reply.observed, reply.usage)
            if proc.returncode:
                raise self.error("CLI failed", reply.observed, reply.usage)
            if diagnostic:
                raise self.error("unexpected CLI diagnostic", reply.observed, reply.usage)
            try:
                self._check(deadline)
            except self.error as exc:
                raise self.error(str(exc), reply.observed, reply.usage) from None
            return reply
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            # Do not expose process output, argument values or parser excerpts.
            pass
        raise self.error("invalid transport or event stream")

    def _check(self, deadline):
        if self.cancel is not None and self.cancel.is_set():
            raise self.error("cancelled")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise self.error("timeout")
        return min(remaining, 0.05)

    def _exchange(self, proc, context, deadline):
        """Bound combined output even when stdin stalls or stderr floods."""
        max_bytes = self.max_bytes
        output = bytearray()
        diagnostic = False
        complete = False
        with selectors.DefaultSelector() as poll:
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                os.set_blocking(pipe.fileno(), False)
                poll.register(pipe, selectors.EVENT_WRITE if pipe is proc.stdin else selectors.EVENT_READ)
            while poll.get_map():
                try:
                    interval = self._check(deadline)
                except self.error as exc:
                    if complete:
                        return bytes(output), diagnostic, str(exc)
                    raise
                for key, _ in poll.select(interval):
                    pipe = key.fileobj
                    if pipe is proc.stdin:
                        if context:
                            try:
                                context = context[os.write(key.fd, context):]
                            except BlockingIOError:
                                # Readiness can change before nonblocking I/O.
                                # Poll the same pipe under the original deadline.
                                continue
                        if not context:
                            poll.unregister(pipe)
                            pipe.close()
                        continue
                    try:
                        chunk = os.read(key.fd, min(16384, max_bytes + 1))
                    except BlockingIOError:
                        continue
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
                        raise self.error("output limit exceeded")
                    if pipe is proc.stdout:
                        output.extend(chunk)
        return bytes(output), diagnostic, None

    def _wait(self, proc, deadline):
        while proc.poll() is None:
            try:
                proc.wait(timeout=self._check(deadline))
            except subprocess.TimeoutExpired:
                continue
        self._check(deadline)
