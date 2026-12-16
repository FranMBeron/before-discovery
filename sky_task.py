"""Deterministic engineering task over invented stacks, with no access to labels."""
import json
import math

from ledger import file_digest


class SkyDomain:
    version = "aperture.v1"
    implementation_sha256 = file_digest(__file__)

    def validate_prediction(self, name, prediction):
        if (name != "stack.v1" or type(prediction) is not dict
                or prediction.keys() != {"min_snr", "unit"} or prediction["unit"] != "adu"
                or type(prediction["min_snr"]) is not float
                or not 0 < prediction["min_snr"] <= 1000):
            raise ValueError("expected a bounded signal-to-noise prediction in ADU")

    def assess(self, plan, result):
        if (result.keys() != {"flux", "uncertainty", "unit"} or result["unit"] != "adu"
                or any(type(result[k]) is not float or not math.isfinite(result[k])
                       for k in ("flux", "uncertainty")) or result["uncertainty"] <= 0):
            raise ValueError("expected finite flux and positive uncertainty in ADU")
        snr = result["flux"] / result["uncertainty"]
        if not math.isfinite(snr):
            raise ValueError("invalid signal-to-noise ratio")
        offsets = {k: plan["arguments"][k] for k in ("dx", "dy")}
        return json.dumps({**result, **offsets}, sort_keys=True), snr >= plan["prediction"]["min_snr"]


class OffsetPlanner:
    """Probe the supplied track and two neighbors, then follow the stronger side.

    Thresholds and token charges are fixed fixture parameters, without statistical
    significance. The planner only knows the input hash and the selected context.
    """

    cost = 2

    def __init__(self, input_sha256):
        self._input = input_sha256

    def propose(self, context, max_tokens, *, completed=0):
        if type(max_tokens) is not int or max_tokens < self.cost:
            raise ValueError("two simulated tokens required")
        samples = {}
        refs = []
        for line in context.splitlines():
            record = json.loads(line)
            if record["type"] == "observation":
                if record["failed"]:
                    return {"abstain": "Incomplete aperture coverage", "refs": [record["ref"]]}, self.cost
                row = json.loads(record["summary"])
                samples[row["dx"]] = row["flux"] / row["uncertainty"]
                refs.append(record["ref"])
        if len(samples) != completed:
            return {"abstain": "Incomplete measurement history", "refs": refs}, self.cost
        for dx in (0, 2, -2):
            if dx not in samples:
                break
        else:
            best = max((-2, 2), key=samples.get)
            dx = 2 * best
            if samples[best] < 3 or dx in samples:
                return {"abstain": "No remaining supported offset", "refs": refs}, self.cost
        return {
            "name": "stack.v1", "arguments": dict(input_sha256=self._input, dx=dx, dy=0),
            "prediction": {"unit": "adu", "min_snr": 15.0},
            "max_tokens": 1, "stop": "match", "refs": refs,
        }, self.cost


def drive(runtime, planner):
    """Advance an offline offset task until terminal or awaiting reconciliation."""
    if type(planner) is not OffsetPlanner:
        raise ValueError("only the offline offset planner is supported")
    if runtime.planning_tokens < planner.cost:
        raise ValueError("offset planner exceeds the per-request limit")
    while runtime.status in ("ready", "prepared"):
        if runtime.status == "ready" and not runtime.prepare_next():
            return
        if runtime.execute_prepared():
            continue
        request = runtime.claim_prepared()
        if request is None:
            return
        proposal, used = planner.propose(request.payload["context"], request.tokens,
                                         completed=runtime.steps)
        runtime.submit(request.action, used, proposal)
