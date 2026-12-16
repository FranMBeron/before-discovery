"""Passive external accounting for one trial, independent of the participant.

The controller supplies cumulative elapsed seconds from trial start. Work
events contain non-overlapping deltas (except memory, which is a peak).
Explicit zero means measured zero. Omitting a measurement leaves its total
unknown even if later events supply it. Shared preparation stays outside a
trial. This recorder cannot enforce OS limits or authorize dispatch.
"""
from copy import deepcopy
from fractions import Fraction
from math import isfinite


LIMITS = frozenset({"tokens", "wall_seconds", "cpu_seconds", "gpu_seconds",
                    "memory_bytes", "data_bytes"})
CAMPAIGN_LIMITS = LIMITS | {"cost"}
_METRICS = ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens",
            "cpu_seconds", "gpu_seconds", "memory_bytes", "bytes_read",
            "bytes_transferred", "cost")
_OPERATIONS = {"provider", "tool", "retry", "coding"}
_ATTEMPTS = _OPERATIONS | {"process"}
_WORK = _ATTEMPTS | {"setup", "planning", "orchestration"}
_EVENTS = _WORK | {"intervention", "incident", "finish"}
_STATUSES = {"ok", "failed", "timeout", "crash", "abstention", "budget_exhausted",
             "rejected", "interrupted"}


def _validate(name, value):
    if type(value) is int and value >= 0:
        return
    if (name.endswith("_seconds") or name == "cost") and type(value) is float:
        if isfinite(value) and value >= 0:
            return
    raise ValueError("invalid measurement for " + name)


def _total(values):
    return None if None in values else sum(values)


def exact(value):
    """Use the JSON decimal value so sub-ULP charges survive comparison."""
    return Fraction(str(value)) if type(value) is float else value


def reported(total):
    """Keep exact comparisons private and return a JSON-compatible number."""
    if type(total) is int:
        return total
    try:
        return float(total)
    except OverflowError:
        if total.denominator == 1:
            return total.numerator
        raise ValueError("unrepresentable aggregate")


class Observer:
    """One external writer. A retry event records one additional attempt.

    Count the initial provider/tool invocation and each retry once. Mark a
    failed attempt with its own status and close with a separate finish event.
    An intervention is assistance unless explicitly classified otherwise.
    """

    def __init__(self, limits):
        if type(limits) is not dict or limits.keys() not in (LIMITS, CAMPAIGN_LIMITS):
            raise ValueError("expected common preview or campaign limits")
        for name, value in limits.items():
            _validate(name, value)
            if not value and name not in ("gpu_seconds", "cost"):
                raise ValueError("expected positive limit for " + name)
        self._limits = limits.copy()
        self._events = []

    def record(self, kind, elapsed, *, usage=None, status="ok", assistance=None):
        if (type(kind) is not str or kind not in _EVENTS
                or type(status) is not str or status not in _STATUSES):
            raise ValueError("unknown event or status")
        _validate("wall_seconds", elapsed)
        if self._events:
            last = self._events[-1]
            if last["kind"] == "finish" or elapsed < last["elapsed"]:
                raise ValueError("trial is closed or timestamp went backwards")
        if assistance is None:
            assistance = kind == "intervention"
        if type(assistance) is not bool or (assistance and kind != "intervention"):
            raise ValueError("invalid intervention flag")
        if usage is None and kind in _WORK:
            usage = {}
        if usage is not None:
            if type(usage) is not dict or usage.keys() - set(_METRICS):
                raise ValueError("unknown usage fields")
            for name, value in usage.items():
                if value is not None:
                    _validate(name, value)
            for subset, total in (("cached_tokens", "input_tokens"),
                                  ("reasoning_tokens", "output_tokens")):
                if None not in (usage.get(subset), usage.get(total)) and usage[subset] > usage[total]:
                    raise ValueError("token subset exceeds total")
            usage = usage.copy()
        self._events.append(dict(kind=kind, elapsed=elapsed, usage=usage,
                                 status=status, assistance=assistance))

    @property
    def events(self):
        return deepcopy(self._events)

    def summary(self):
        events = self._events
        measured = [e["usage"] for e in events if e["usage"] is not None]
        metrics = {}
        totals = {}
        for name in _METRICS:
            values = [u.get(name) for u in measured]
            value = None
            if values and None not in values:
                totals[name] = max(values) if name == "memory_bytes" else sum(map(exact, values))
                value = reported(totals[name])
                _validate(name, value)
            metrics[name] = value
        metrics["wall_seconds"] = events[-1]["elapsed"] if events else None
        # Cached and reasoning tokens are subsets. Data charges both I/O deltas.
        metrics["tokens"] = _total([metrics["input_tokens"], metrics["output_tokens"]])
        metrics["data_bytes"] = _total([metrics["bytes_read"], metrics["bytes_transferred"]])
        missing = sorted(name for name in self._limits if metrics[name] is None)
        exceeded = sorted(name for name in self._limits if metrics[name] is not None
                          and totals.get(name, exact(metrics[name])) > exact(self._limits[name]))
        status = "incomplete"
        if events and events[-1]["kind"] == "finish":
            status = events[-1]["status"]
        assisted = any(e["assistance"] for e in events)
        reason = None
        if status != "ok":
            reason = status
        elif assisted:
            reason = "assisted"
        elif exceeded:
            reason = "limit_exceeded"
        elif missing:
            reason = "unverified_limit"
        elif not any(e["kind"] in _OPERATIONS and e["status"] == "ok"
                     for e in events):
            reason = "no_successful_attempt"
        return {
            "status": status, "metrics": metrics, "limits": self._limits.copy(),
            "events": self.events,
            "missing": missing, "exceeded": exceeded, "within_limits": not (missing or exceeded),
            "assisted": assisted, "failure_reason": reason,
            "attempts": sum(e["kind"] in _ATTEMPTS for e in events),
            "retries": sum(e["kind"] == "retry" for e in events),
            "failures": sum(e["kind"] in _WORK and e["status"] != "ok" for e in events),
            "interventions": sum(e["kind"] == "intervention" for e in events),
            "incidents": sum(e["kind"] == "incident" for e in events),
        }
