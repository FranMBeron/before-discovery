"""Versioned operations registered by trusted application code at construction."""
from dataclasses import dataclass
import re
from types import MappingProxyType
from typing import Callable, Iterable, Optional, Protocol

from ledger import digest


class Registry(Protocol):
    @property
    def implementation_sha256(self) -> Optional[str]: ...

    @property
    def input_sha256(self) -> str: ...

    @property
    def registry_sha256(self) -> str: ...

    def validate(self, name: str, arguments: dict) -> None: ...

    def execute(self, name: str, arguments: dict) -> dict: ...


@dataclass(frozen=True)
class IntegerArgument:
    name: str
    minimum: int
    maximum: int

    def __post_init__(self):
        if (type(self.name) is not str or not re.fullmatch("[a-z][a-z0-9_]*", self.name)
                or self.name == "input_sha256"):
            raise ValueError("invalid or reserved argument name")
        if (type(self.minimum) is not int or type(self.maximum) is not int
                or self.minimum > self.maximum):
            raise ValueError("expected inclusive integer bounds")


@dataclass(frozen=True)
class Operation:
    name: str
    arguments: tuple[IntegerArgument, ...]
    handler: Callable[..., dict]

    def __post_init__(self):
        if type(self.name) is not str or not re.fullmatch(r"[a-z][a-z0-9_]*\.v[1-9][0-9]*", self.name):
            raise ValueError("expected a versioned operation name")
        if (type(self.arguments) is not tuple
                or any(type(a) is not IntegerArgument for a in self.arguments)
                or len({a.name for a in self.arguments}) != len(self.arguments)):
            raise ValueError("expected a tuple of distinct integer arguments")
        if not callable(self.handler):
            raise ValueError("expected a trusted handler")


class ToolRegistry:
    """Bind one input to a fixed set of stateless operations.

    The fingerprint covers names, versions and argument bounds in canonical
    order. The protocol separately pins the implementation and input data.
    Handlers receive only validated integer keyword arguments.
    """

    def __init__(self, input_sha256: str, operations: Iterable[Operation], *,
                 implementation_sha256: Optional[str] = None):
        if (type(input_sha256) is not str or not re.fullmatch("[0-9a-f]{64}", input_sha256)
                or input_sha256 == "0" * 64):
            raise ValueError("expected a nonzero input digest")
        entries = {}
        for op in operations:
            if type(op) is not Operation or op.name in entries:
                raise ValueError("invalid or duplicate operation")
            entries[op.name] = op
        self._operations = MappingProxyType(entries)
        self._digest = input_sha256
        self._implementation = implementation_sha256
        schema = {op.name: {a.name: [a.minimum, a.maximum] for a in op.arguments}
                  for op in entries.values()}
        self._registry_sha256 = digest({"schema": 1, "integer_arguments": schema})

    @property
    def implementation_sha256(self) -> Optional[str]:
        return self._implementation

    @property
    def input_sha256(self) -> str:
        return self._digest

    @property
    def registry_sha256(self) -> str:
        return self._registry_sha256

    def validate(self, name: str, arguments: dict) -> None:
        if type(name) is not str or name not in self._operations:
            raise ValueError("unregistered operation")
        fields = self._operations[name].arguments
        expected = {"input_sha256"} | {a.name for a in fields}
        if type(arguments) is not dict or arguments.keys() != expected:
            raise ValueError("unexpected or missing arguments")
        ref = arguments["input_sha256"]
        if type(ref) is not str or ref != self.input_sha256:
            raise ValueError("unexpected input reference")
        for arg in fields:
            value = arguments[arg.name]
            if type(value) is not int or not arg.minimum <= value <= arg.maximum:
                raise ValueError("expected a bounded integer for " + arg.name)

    def execute(self, name: str, arguments: dict) -> dict:
        if type(arguments) is not dict:
            raise ValueError("expected an argument object")
        arguments = arguments.copy()
        self.validate(name, arguments)
        del arguments["input_sha256"]
        return self._operations[name].handler(**arguments)
