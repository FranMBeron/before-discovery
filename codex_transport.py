"""Opt-in, single-turn POSIX planner transport. No workflow enables this.

This is not the A/B/C coding environment or an isolation mechanism. Read-only
mode alone cannot exclude tool use. Reject non-planning events, require an
external sandbox, and leave live verification to a separately authorized
operator. Local help describes the CLI flags, not the JSONL metadata or which
legacy config values the service will honor. Missing evidence blocks use.
"""
from copy import deepcopy
from dataclasses import dataclass
import json
import os
from pathlib import Path
from threading import Lock

from harness.jsonutil import check_json
from ledger import digest, file_digest
from planner_transport import PlannerError, PlannerTransport, Reply, parse_object
from preflight import _fields, _hash, _identifier, validate_settings


_IDENTITY = ("model", "model_provider", "model_reasoning_effort", "service_tier",
             "context_window", "sampling", "unobservable", "fallback", "request_sha256")
_TOKENS = {"input_tokens": "input_tokens", "output_tokens": "output_tokens",
           "cached_input_tokens": "cached_tokens", "reasoning_output_tokens": "reasoning_tokens"}


class CodexError(PlannerError):
    identity = _IDENTITY
    receipt = None


@dataclass(frozen=True)
class CodexReply(Reply):
    receipt: dict


def _identity(settings, request_sha256):
    return dict(model=settings["revision"], model_provider=settings["provider"],
                model_reasoning_effort=settings["effort"], service_tier=settings["tier"],
                context_window=settings["context_window"], sampling=settings["sampling"],
                unobservable=settings["unobservable"], fallback=settings["fallback"],
                request_sha256=request_sha256)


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


class CodexTransport(PlannerTransport):
    """Planner compatible with mock_provider.Provider, disabled by default.

    Supply a trusted absolute executable and a closed proposal schema. The
    token allowance is checked on the returned receipt. It cannot prevent
    provider spending. Each instance is for a single claimed action. The
    hypothetical request echo and observed settings are tested using fake
    CLIs only. Durable deduplication belongs to the external claim ledger.
    """

    error = CodexError

    def __init__(self, executable, schema, *, settings=None, trial=None,
                 action=None, campaign_sha256=None, cli_sha256=None, schema_sha256=None,
                 token_ceiling=None, **kwargs):
        super().__init__(executable, schema, **kwargs)
        self._frozen_matches = self.matches
        self._scope = None
        self._claim = Lock()
        pins = (settings, trial, action, campaign_sha256, cli_sha256, schema_sha256, token_ceiling)
        if not self.enabled and all(v is None for v in pins):
            return
        validate_settings(settings)
        _identifier(trial)
        _identifier(action)
        _hash(campaign_sha256)
        if schema_sha256 is not None and schema_sha256 != digest(schema):
            raise ValueError("planner schema differs from claim")
        if token_ceiling is not None and (type(token_ceiling) is not int or token_ceiling < 1):
            raise ValueError("expected a positive token ceiling")
        if cli_sha256 is None and self.enabled:
            cli_sha256 = self._executable_pin()
        _hash(cli_sha256)
        self._scope = json.dumps(dict(trial=trial, action=action, campaign_sha256=campaign_sha256,
                                      cli_sha256=cli_sha256, settings=settings, schema_sha256=digest(schema),
                                      token_ceiling=token_ceiling))

    def _executable_pin(self):
        try:
            if self.executable.is_symlink() or not self.executable.is_file():
                raise CodexError("expected a regular CLI executable")
            return file_digest(self.executable)
        except OSError:
            raise CodexError("unavailable CLI executable") from None

    def _binding(self, context, max_tokens):
        if self._scope is None:
            raise ValueError("snapshot and claim required")
        scope = json.loads(self._scope)
        if max_tokens > scope["settings"]["context_window"]:
            raise ValueError("allowance exceeds context window")
        if scope["token_ceiling"] is not None and max_tokens > scope["token_ceiling"]:
            raise ValueError("allowance exceeds campaign ceiling")
        if digest(parse_object(self.schema)) != scope["schema_sha256"]:
            raise ValueError("schema drift")
        scope.update(context_sha256=digest(context), allowance=max_tokens)
        scope["request_sha256"] = digest(scope)
        return scope

    def request(self, context: str, max_tokens: int) -> CodexReply:
        self._validate_request(context, max_tokens)
        binding = self._binding(context, max_tokens)
        if not self._claim.acquire(blocking=False):
            raise CodexError("action already claimed")
        self._expected = _identity(binding["settings"], binding["request_sha256"])
        try:
            reply = super().request(context, max_tokens)
        except CodexError as error:
            error.receipt = dict(binding, observed=deepcopy(error.observed), usage=error.usage.copy(),
                                 proposal_sha256=None, status=str(error))
            raise
        receipt = dict(binding, observed=deepcopy(reply.observed), usage=reply.usage.copy(),
                       proposal_sha256=digest(reply.proposal), status="ok")
        return CodexReply(reply.proposal, reply.observed, reply.usage, receipt)

    def verify(self, receipt, expected_sha256, context, max_tokens, proposal):
        """Replay a successful turn against a trusted pin and the original claim."""
        self._validate_context(context, max_tokens)
        _hash(expected_sha256)
        check_json(receipt)
        check_json(proposal)
        if (type(receipt) is not dict or digest(receipt) != expected_sha256
                or not self._frozen_matches(proposal)):
            raise ValueError("receipt commitment or proposal mismatch")
        binding = self._binding(context, max_tokens)
        usage = receipt.get("usage")
        _fields(usage, set(_TOKENS.values()))
        checked = _usage({wire: usage[key] for wire, key in _TOKENS.items()})
        if (None in (checked["input_tokens"], checked["output_tokens"])
                or checked["input_tokens"] + checked["output_tokens"] > max_tokens):
            raise ValueError("unverified token usage")
        observed = _identity(binding["settings"], binding["request_sha256"])
        expected = dict(binding, observed=observed, usage=checked,
                        proposal_sha256=digest(proposal), status="ok")
        if digest(expected) != expected_sha256:
            raise ValueError("receipt scope or identity mismatch")

    def _command(self, cwd):
        Path(cwd, "schema.json").write_text(self.schema, encoding="utf-8")
        requested = self._expected
        args = [self.executable, "exec", "--model", requested["model"], "--strict-config",
                "--json", "--ephemeral", "--ignore-user-config", "--ignore-rules",
                "--disable", "shell_tool", "--disable", "multi_agent",
                "--sandbox", "read-only", "--skip-git-repo-check", "--output-schema", "schema.json"]
        config = {k: requested[k] for k in ("model_provider", "model_reasoning_effort", "service_tier")}
        config.update(model_context_window=requested["context_window"], **requested["sampling"])
        for key, value in config.items():
            if value is not None:
                args.extend(["-c", key + "=" + json.dumps(value)])
        args.extend(["-c", 'approval_policy="never"', "-c", 'web_search="disabled"', "-"])
        # CLI handles its existing login. Never inspect credentials or forward
        # ambient tokens, provider redirects, or additional CLI configuration.
        env = {k: os.environ[k] for k in ("HOME", "CODEX_HOME", "PATH") if k in os.environ}
        env["BD_REQUEST_SHA256"] = requested["request_sha256"]
        if self._executable_pin() != json.loads(self._scope)["cli_sha256"]:
            raise CodexError("CLI executable changed")
        return args, env

    def _parse(self, output, max_tokens) -> Reply:
        # Accept exactly one new thread and turn. Do not select the last message
        # from multiple attempts, a tool transcript or a partially failed turn.
        if output.count(b"\n") > 32:
            raise ValueError("too many events")
        rows = [parse_object(line.decode("utf-8")) for line in output.split(b"\n") if line.strip()]
        kinds = [r["type"] for r in rows]
        if (len(rows) < 3 or kinds[:2] != ["thread.started", "turn.started"]
                or kinds[-1] != "turn.completed"
                or any(kind not in ("item.started", "item.completed") for kind in kinds[2:-1])):
            raise ValueError("unexpected event sequence")
        usage = _usage(rows[-1].get("usage"))
        observed = dict.fromkeys(_IDENTITY)
        fields = {"thread.started": {"thread_id"}, "turn.started": set(),
                  "item.completed": {"item"}, "turn.completed": {"usage"}}
        for row in rows:
            if row["type"] not in fields:
                raise CodexError("unexpected item event", observed, usage)
            if row.keys() - fields[row["type"]] - {"type"} - self._expected.keys():
                raise CodexError("unexpected event metadata", observed, usage)
            for key, expected in self._expected.items():
                if key in row:
                    if digest(row[key]) != digest(expected):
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
            proposal = parse_object(rows[-2]["item"]["text"])
            # Diagnostics may wrap matches. They receive a copy and cannot
            # broaden the original contract or rewrite the parsed answer.
            if self.matches(deepcopy(proposal)) and self._frozen_matches(proposal):
                return Reply(proposal, observed, usage)
        except (TypeError, KeyError, ValueError, RecursionError):
            pass
        raise CodexError("invalid structured answer", observed, usage)
