"""One deterministic coding provider double, restricted to invented scenes."""
import json


class FixtureProvider:
    def __init__(self):
        self.fail_once = False

    @staticmethod
    def raw_program(dx):
        # The common brief specifies five integer centers. Express the A
        # solution as reductions over rectangles in the ordinary workbench.
        sigma = ["mad_all", 1.4826, "*"]
        return dict(op="reduce", boxes=[[9 + i + dx, 11, 3, 3] for i in range(5)],
                    unit="adu", outputs={
                        "flux": ["total", "count", "median_all", "*", "-", "mean"],
                        "uncertainty": sigma + sigma + ["*", "count", "*", "sum", "sqrt", 5, "/"]})

    def propose(self, context, max_tokens):
        if (type(max_tokens) is not int or max_tokens < 2 or type(context) is not str
                or len(context.encode()) > 8192):
            raise ValueError("outside fixture planning limits")
        request = json.loads(context)
        if self.fail_once:
            self.fail_once = False
            return {"failed": True}, 2
        phase = request["phase"]
        if phase == "edit":
            return {"op": "write", "program": ["x", "y", "/"]}, 2
        if phase == "test":
            return {"op": "test", "values": [6., 2.]}, 2
        if phase != "plan":
            raise ValueError("unknown planning phase")
        refs = []
        if "context" in request:
            # C has only the context actually selected by its private runtime.
            history = []
            for line in request["context"].splitlines():
                item = json.loads(line)
                if item["type"] == "observation":
                    sample = json.loads(item["summary"])
                    refs.append(item["ref"])
                    history.append(dict(dx=sample["dx"], snr=sample["flux"] / sample["uncertainty"]))
        else:
            history = request["samples"]
        values = {s["dx"]: s["snr"] for s in history}
        if len(values) != request.get("steps", len(history)):
            return dict(abstain="Missing evidence", refs=refs), 2
        for dx in (0, 2, -2):
            if dx not in values:
                break
        else:
            best = max((2, -2), key=values.get)
            if values[best] < 3:
                return dict(abstain="Neither side supports another measurement", refs=refs), 2
            dx = 2 * best
        if not request["tools"]:
            return self.raw_program(dx), 2
        return dict(name="stack.v1", arguments=dict(input_sha256=request["input_sha256"], dx=dx, dy=0),
                    max_tokens=1, refs=refs, stop="always" if abs(dx) == 4 else "continue",
                    prediction=dict(unit="adu", min_snr=15.)), 2
