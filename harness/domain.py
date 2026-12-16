"""Trusted, deterministic domain policies. No participant-provided callbacks."""
from functools import lru_cache
import inspect
import re
from typing import Protocol

from ledger import digest
from tool_registry import Registry, ToolRegistry


class Domain(Protocol):
    version: str
    implementation_sha256: str

    def validate_prediction(self, name: str, prediction: object) -> None: ...

    def assess(self, plan: dict, result: dict) -> tuple[str, bool]: ...


@lru_cache(maxsize=128)
def _source_digest(code):
    # Cache code only, never retain bound instances or closure data.
    try:
        return digest(inspect.getsource(code))
    except (TypeError, OSError) as exc:
        raise ValueError("expected inspectable Python implementation") from exc


def _identity(fn):
    """Use stable source identities, independent of process IDs and checkout paths."""
    if inspect.ismethod(fn):
        fn = fn.__func__
    # Two lambdas on one line can share a qualified name and source fragment.
    if (not inspect.isfunction(fn) or fn.__code__.co_name == "<lambda>"
            or inspect.iscoroutinefunction(fn)
            or inspect.isgeneratorfunction(fn) or inspect.isasyncgenfunction(fn)
            or fn in (Domain.validate_prediction, Domain.assess, Registry.validate, Registry.execute)):
        raise ValueError("expected a concrete synchronous Python implementation")
    return [fn.__module__, fn.__qualname__, _source_digest(fn.__code__)]


def fingerprint(domain: Domain, registry) -> str:
    """Bind the selected code as well as its declared package digests.

    Dependencies, closure data and configuration must still be frozen by
    the caller in the implementation, input and protocol commitments.
    """
    version = getattr(domain, "version", None)
    if type(version) is not str or not re.fullmatch(r"[a-z][a-z0-9_]*\.v[1-9][0-9]*", version):
        raise ValueError("expected a versioned domain")
    pins = [getattr(obj, "implementation_sha256", None) for obj in (domain, registry)]
    for pin in pins:
        if type(pin) is not str or not re.fullmatch("[a-f0-9]{64}", pin) or not int(pin, 16):
            raise ValueError("expected pinned domain and tool implementations")
    methods = {}
    for name in ("validate_prediction", "assess"):
        method = getattr(domain, name, None)
        methods[name] = _identity(method)
        try:
            inspect.signature(method).bind(None, None)
        except TypeError as exc:
            raise ValueError("invalid domain method signature") from exc
    classes = [[cls.__module__, cls.__qualname__] for cls in (type(domain), type(registry))]
    for name in ("validate", "execute"):
        # Execution may be wrapped by the trusted worker for instrumentation.
        # Input validation always runs inside the authorization boundary.
        method = getattr(registry, name, None)
        methods[name] = _identity(method if name == "validate" else getattr(type(registry), name, None))
        try:
            inspect.signature(method).bind(None, None)
        except TypeError as exc:
            raise ValueError("invalid registry method signature") from exc
    handlers = {}
    if isinstance(registry, ToolRegistry):
        # The schema digest intentionally excludes handler selection.
        for name, op in registry._operations.items():
            handlers[name] = _identity(op.handler)
            try:
                inspect.signature(op.handler).bind(**{arg.name: arg.minimum for arg in op.arguments})
            except TypeError as exc:
                raise ValueError("operation does not accept its declared arguments") from exc
    return digest([version, *pins, classes, methods, handlers])
