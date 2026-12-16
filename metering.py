"""Common serial gate for trusted, synchronous offline fixtures.

The controller supplies exact synthetic usage and duration in advance. This
does not measure or enforce actual host time, memory or provider consumption.
"""
from copy import deepcopy
from typing import Callable, TypeVar

from observer import Observer


T = TypeVar("T")


class LimitError(ValueError):
    """The simulated operation was not invoked."""


class UnverifiedTokens(ValueError):
    """A dispatched operation did not confirm its projected token usage."""


class Meter:
    def __init__(self, limits: dict):
        self._observer = Observer(limits)
        self._elapsed = 0
        self._closed = False
        self._active = False

    def perform(self, kind: str, usage: dict, duration: int, operation: Callable[[], T]) -> T:
        """Admit work once or close the trial without charging unperformed work."""
        if self._active:
            raise RuntimeError("nested operations are not supported")
        if self._closed:
            raise LimitError("trial is closed")

        # Use the same accounting rules for admission and final observation.
        try:
            if not callable(operation):
                raise ValueError("expected a callable operation")
            if kind not in ("provider", "tool", "retry", "setup", "planning", "orchestration"):
                raise ValueError("expected a measured work event")
            if type(usage) is not dict or type(duration) is not int or duration < 0:
                raise ValueError("expected synthetic usage and a nonnegative integer duration")
            usage = usage.copy()
            elapsed = self._elapsed + duration
            candidate = deepcopy(self._observer)
            candidate.record(kind, elapsed, usage=usage)
            summary = candidate.summary()
        except (ValueError, OverflowError) as exc:
            self.finish("rejected")
            raise LimitError("invalid simulated operation") from exc
        if not summary["within_limits"]:
            self.finish("rejected" if summary["missing"] else "budget_exhausted")
            raise LimitError(f"unverified or excessive usage: {summary['missing'] + summary['exceeded']}")

        self._active = True
        self._elapsed = elapsed
        try:
            result = operation()
        except UnverifiedTokens:
            # The tick and its cost are known. A projection is not a receipt.
            usage.update(input_tokens=None, output_tokens=None, cached_tokens=None,
                         reasoning_tokens=None)
            self._observer.record(kind, elapsed, usage=usage, status="rejected")
            raise
        except BaseException:
            self._observer.record(kind, elapsed, usage=usage, status="failed")
            raise
        else:
            self._observer = candidate
            return result
        finally:
            self._active = False

    def finish(self, status: str = "ok") -> dict:
        """Close once. A later call cannot revise the original terminal status."""
        if self._active:
            raise RuntimeError("operation in progress")
        if not self._closed:
            self._observer.record("finish", self._elapsed, status=status)
            self._closed = True
        return self._observer.summary()
