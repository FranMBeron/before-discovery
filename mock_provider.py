"""Offline proposal interface and deterministic fixture provider."""
from collections import deque
from math import isfinite
from typing import Protocol


class Provider(Protocol):
    def propose(self, context: str, max_tokens: int) -> tuple[dict, int]:
        """Return a proposal and the token usage for this call."""
        ...


def _copy_script(replies: list[dict]) -> list[dict]:
    """Copy strict JSON with bounded nesting, value count and total UTF-8 text."""
    nodes_left = 16384
    bytes_left = 2**20

    def copy_value(value, depth=0):
        nonlocal nodes_left, bytes_left
        nodes_left -= 1
        if nodes_left < 0 or depth > 64:
            raise ValueError("script too large or deeply nested")
        if type(value) is dict:
            result = {}
            for key, item in value.items():
                if type(key) is not str:
                    raise ValueError("expected JSON string keys")
                result[copy_value(key, depth + 1)] = copy_value(item, depth + 1)
            return result
        if type(value) is list:
            return [copy_value(item, depth + 1) for item in value]
        if type(value) is str:
            if len(value) > bytes_left:
                raise ValueError("script text too large")
            bytes_left -= len(value.encode("utf-8"))
            if bytes_left < 0:
                raise ValueError("script text too large")
        elif type(value) is int:
            if value.bit_length() > 4096:
                raise ValueError("script integer too large")
        elif type(value) is float:
            if not isfinite(value):
                raise ValueError("expected a finite number")
        elif value is not None and type(value) is not bool:
            raise ValueError("expected a JSON value")
        return value

    if (type(replies) is not list or len(replies) > nodes_left
            or any(type(r) is not dict for r in replies)):
        raise ValueError("expected a bounded list of proposal objects")
    return copy_value(replies)


class ScriptedProvider:
    """Consume one independent reply per accepted call, including invalid proposals."""

    def __init__(self, replies: list[dict]):
        self._replies = deque(_copy_script(replies))
        self._calls: list[str] = []

    @property
    def calls(self) -> list[str]:
        return self._calls.copy()

    def propose(self, context: str, max_tokens: int) -> tuple[dict, int]:
        if type(max_tokens) is not int or max_tokens < 2:
            raise ValueError("expected a budget of at least two synthetic tokens")
        # The first turn can legitimately have no prior context.
        if type(context) is not str or len(context) > 65536 or len(context.encode("utf-8")) > 65536:
            raise ValueError("expected at most 64 KiB of UTF-8 context")
        if not self._replies:
            raise ValueError("script exhausted")
        self._calls.append(context)
        return self._replies.popleft(), 2
