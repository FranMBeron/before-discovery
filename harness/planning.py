"""C proposal policy for a domain prediction and a registered tool."""
from copy import deepcopy
from dataclasses import dataclass

from tool_registry import Registry
from .memory import Memory
from .jsonutil import check_json


@dataclass(frozen=True)
class Policy:
    steps: int = 3
    context_bytes: int = 2048
    planning_tokens: int = 64

    def __post_init__(self):
        for bound in (self.steps, self.context_bytes, self.planning_tokens):
            if type(bound) is not int or bound <= 0:
                raise ValueError("positive integer planning bounds required")


def validate_proposal(raw: dict, registry: Registry, memory: Memory, remaining: int, *, domain=None) -> dict:
    """Accept only a bounded operation. Text is never interpreted as code."""
    if type(raw) is dict and raw.keys() == {"abstain", "refs"}:
        reason = raw["abstain"]
        if type(reason) is not str or not reason.strip() or len(reason.encode()) > 512:
            raise ValueError("expected a bounded abstention reason")
        memory.validate_refs(raw["refs"])
        return deepcopy(raw)
    fields = {"name", "arguments", "refs", "prediction", "max_tokens", "stop"}
    if type(raw) is not dict or raw.keys() != fields:
        raise ValueError("invalid proposal fields")
    if type(raw["stop"]) is not str or raw["stop"] not in ("match", "always", "continue"):
        raise ValueError("unknown stopping rule")
    check_json(raw)
    cost = raw["max_tokens"]
    if type(remaining) is not int or type(cost) is not int or not 0 < cost <= remaining:
        raise ValueError("proposal exceeds available tokens or has invalid cost")
    memory.validate_refs(raw["refs"])
    registry.validate(raw["name"], raw["arguments"])
    if domain is None:
        domain = getattr(registry, "domain", None)
    if domain is None:
        raise ValueError("missing prediction contract")
    domain.validate_prediction(raw["name"], raw["prediction"])
    return deepcopy(raw)
