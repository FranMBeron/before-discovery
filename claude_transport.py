"""Optional Claude Code structured planner. No workflow enables this adapter."""
import os
import re

from planner_transport import PlannerError, PlannerTransport, Reply, parse_object


class ClaudeError(PlannerError):
    identity = ("model", "model_provider")


_COUNTS = {"input_tokens": "inputTokens", "cache_creation_input_tokens": "cacheCreationInputTokens",
           "cache_read_input_tokens": "cacheReadInputTokens", "output_tokens": "outputTokens"}


def _count(value):
    if value is not None and (type(value) is not int or value < 0):
        raise ValueError("invalid token count")
    return value


def _usage(raw, detail):
    # Anthropic reports three disjoint input categories. An absent category
    # cannot be assumed to be zero, even if the prompt is short.
    counts = {key: _count(raw.get(key)) for key in _COUNTS}
    for key, field in _COUNTS.items():
        if field in detail and _count(detail[field]) != counts[key]:
            raise ValueError("conflicting usage receipts")
    output = counts.pop("output_tokens") or None
    thinking = _count(detail.get("thinkingTokens"))
    if thinking is not None and thinking > (output or 0):
        raise ValueError("invalid reasoning count")
    total = None if None in counts.values() else sum(counts.values())
    return dict(input_tokens=total or None, output_tokens=output,
                cached_tokens=counts["cache_read_input_tokens"], reasoning_tokens=thinking)


class ClaudeTransport(PlannerTransport):
    """Provide an explicit Claude model ID and a trusted local CLI path.

    Uses the CLI's own login. Only the result envelope is visible, so an
    external sandbox and independent hard spending limits remain necessary.
    """

    error = ClaudeError

    def __init__(self, executable, schema, *, model, enabled=False, timeout=60,
                 max_bytes=2**20, cancel=None):
        if (type(model) is not str or len(model) > 128
                or not re.fullmatch(r"claude-[a-z0-9]+(?:-[a-z0-9]+)*", model)
                or not re.search(r"[0-9]", model) or model.endswith("-latest")):
            raise ValueError("expected an explicit Claude model ID")
        super().__init__(executable, schema, enabled=enabled, timeout=timeout,
                         max_bytes=max_bytes, cancel=cancel)
        self.model = model

    def _command(self, cwd):
        args = [self.executable, "--print", "--safe-mode", "--no-session-persistence",
                "--disable-slash-commands", "--permission-mode", "dontAsk", "--tools", "",
                "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
                "--model", self.model, "--output-format", "json", "--json-schema", self.schema]
        # Keep ambient API keys, endpoint overrides and provider selection out.
        env = {k: os.environ[k] for k in ("HOME", "PATH") if k in os.environ}
        return args, env

    def _parse(self, output, max_tokens) -> Reply:
        row = parse_object(output.decode("utf-8"))
        if row.get("type") != "result":
            raise ValueError("missing result")
        models = row.get("modelUsage")
        single = type(models) is dict and len(models) == 1
        detail = next(iter(models.values())) if single else None
        raw = row.get("usage")
        raw = raw if type(raw) is dict else {}
        usage = _usage(raw, detail if type(detail) is dict else {})
        if (not single or self.model not in models or type(detail) is not dict
                or detail.get("canonicalModel", self.model) != self.model
                or row.get("model", self.model) != self.model
                or detail.get("provider") not in (None, "anthropic", "firstParty")
                or row.get("fallback") or row.get("fallback_model")):
            raise ClaudeError("unverified model or fallback", usage=usage)
        observed = dict(model=self.model, model_provider=detail.get("provider"))
        tools = raw.get("server_tool_use")
        searches = detail.get("webSearchRequests", 0)
        unexpected_tools = (tools is not None and
                            (type(tools) is not dict or any(type(n) is not int or n != 0
                                                           for n in tools.values())))
        if (row.get("subtype") != "success" or row.get("is_error") is not False
                or type(row.get("session_id")) is not str or not row["session_id"].strip()
                or type(row.get("num_turns")) is not int or row["num_turns"] < 1
                or row.get("permission_denials") != [] or row.get("deferred_tool_use")
                or row.get("errors") or type(searches) is not int or searches != 0 or unexpected_tools):
            raise ClaudeError("failed or unexpected planner activity", observed, usage)
        if None in (usage["input_tokens"], usage["output_tokens"]):
            raise ClaudeError("unverified usage", observed, usage)
        if usage["input_tokens"] + usage["output_tokens"] > max_tokens:
            raise ClaudeError("token allowance exceeded", observed, usage)
        proposal = row.get("structured_output")
        if not self.matches(proposal):
            raise ClaudeError("invalid structured answer", observed, usage)
        return Reply(proposal, observed, usage)
