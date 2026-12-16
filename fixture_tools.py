"""Shared B/C tool boundary. Only invented paired integer sequences are supported."""
from typing import Protocol

from ledger import digest


class Registry(Protocol):
    @property
    def input_sha256(self) -> str: ...

    def validate(self, name: str, arguments: dict) -> None: ...

    def execute(self, name: str, arguments: dict) -> dict: ...


class SyntheticTools:
    """One registered operation over an immutable copy of a synthetic fixture."""

    def __init__(self, inputs: dict):
        if type(inputs) is not dict or inputs.keys() != {"samples", "controls"}:
            raise ValueError("expected paired synthetic inputs")
        for values in inputs.values():
            if type(values) is not list or any(type(x) is not int for x in values):
                raise ValueError("expected integer sequences")
        self._samples = tuple(inputs["samples"])
        self._controls = tuple(inputs["controls"])
        if len(self._samples) < 2 or len(self._samples) != len(self._controls):
            raise ValueError("expected matching inputs with at least two positions")
        self._digest = digest(inputs)

    @property
    def input_sha256(self) -> str:
        return self._digest

    def validate(self, name: str, arguments: dict) -> None:
        if type(name) is not str or name != "pair_sum.v1":
            raise ValueError("unregistered operation")
        if type(arguments) is not dict or arguments.keys() != {"input_sha256", "index"}:
            raise ValueError("expected an input reference and index")
        ref, index = arguments["input_sha256"], arguments["index"]
        if type(ref) is not str or ref != self.input_sha256:
            raise ValueError("unexpected input reference")
        if type(index) is not int or not 0 <= index < len(self._samples) - 1:
            raise ValueError("expected a valid pair start")

    def execute(self, name: str, arguments: dict) -> dict:
        self.validate(name, arguments)
        i = arguments["index"]
        return {"value": sum(self._samples[i:i+2]), "control": sum(self._controls[i:i+2])}
