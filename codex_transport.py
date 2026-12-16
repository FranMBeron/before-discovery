"""Opt-in, single-turn POSIX planner transport. No workflow enables this.

This is not the A/B/C coding environment or an isolation mechanism. Read-only
mode alone cannot exclude tool use. Reject non-planning events, require an
external sandbox, and leave live verification to a separately authorized
operator. Local help describes the CLI flags, not the JSONL metadata or which
legacy config values the service will honor. Missing evidence blocks use.
"""
import json
import os
from pathlib import Path

from planner_transport import PlannerError, PlannerTransport, Reply, parse_object


_REQUESTED = {"model": "gpt-6.3-astra", "model_provider": "openai",
              "model_reasoning_effort": "high", "service_tier": "standard"}
_TOKENS = {"input_tokens": "input_tokens", "output_tokens": "output_tokens",
           "cached_input_tokens": "cached_tokens", "reasoning_output_tokens": "reasoning_tokens"}


class CodexError(PlannerError):
    identity = tuple(_REQUESTED)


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
    provider spending. A dated revision and hard limits remain external gates.
    """

    error = CodexError

    def _command(self, cwd):
        Path(cwd, "schema.json").write_text(self.schema, encoding="utf-8")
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
            proposal = parse_object(rows[-2]["item"]["text"])
            if self.matches(proposal):
                return Reply(proposal, observed, usage)
        except (TypeError, KeyError, ValueError, RecursionError):
            pass
        raise CodexError("invalid structured answer", observed, usage)
