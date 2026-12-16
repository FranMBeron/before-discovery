"""Shared B/C tool boundary. Only invented paired integer sequences are supported."""
from ledger import digest, file_digest
from tool_registry import IntegerArgument, Operation, Registry, ToolRegistry

__all__ = ["Registry", "SyntheticTools"]


class ArithmeticDomain:
    version = "arithmetic.v1"
    implementation_sha256 = file_digest(__file__)

    def validate_prediction(self, name, prediction):
        if name != "pair_sum.v1" or type(prediction) is not int:
            raise ValueError("expected a pair sum prediction")

    def assess(self, plan, result):
        if (result.keys() != {"value", "control"}
                or any(type(x) is not int for x in result.values())):
            raise ValueError("invalid integer result")
        return f"value={result['value']}", result["value"] == plan["prediction"]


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
        self.domain = ArithmeticDomain()
        super().__init__(digest(frozen), [Operation("pair_sum.v1", (index,), pair_sum)],
                         implementation_sha256=file_digest(__file__))
