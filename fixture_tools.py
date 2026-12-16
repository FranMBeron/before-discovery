"""Shared B/C tool boundary. Only invented paired integer sequences are supported."""
from ledger import digest
from tool_registry import IntegerArgument, Operation, Registry, ToolRegistry

__all__ = ["Registry", "SyntheticTools"]


class SyntheticTools(ToolRegistry):
    """One registered operation over an immutable copy of a synthetic fixture."""

    def __init__(self, inputs: dict):
        if type(inputs) is not dict or inputs.keys() != {"samples", "controls"}:
            raise ValueError("expected paired synthetic inputs")
        if any(type(values) is not list for values in inputs.values()):
            raise ValueError("expected integer sequences")
        samples = tuple(inputs["samples"])
        controls = tuple(inputs["controls"])
        if any(type(x) is not int for values in (samples, controls) for x in values):
            raise ValueError("expected integer sequences")
        if len(samples) < 2 or len(samples) != len(controls):
            raise ValueError("expected matching inputs with at least two positions")

        def pair_sum(index: int) -> dict:
            return {"value": sum(samples[index:index+2]), "control": sum(controls[index:index+2])}

        index = IntegerArgument("index", 0, len(samples) - 2)
        frozen = {"samples": list(samples), "controls": list(controls)}
        super().__init__(digest(frozen), [Operation("pair_sum.v1", (index,), pair_sum)])
