"""Two interchangeable fake CLI policies for invented fields, shared by A/B/C.

These deterministic examples exercise the decision interface. They accept only
participant-visible JSON. Neither the hypotheses nor these search algorithms
are constraints on another provider. This file also runs alone in a temporary
directory under isolated Python with the standard library only.
"""
from copy import deepcopy
from hashlib import sha256
import json
from math import sqrt


def _reference(observation):
    data = json.dumps(observation, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(data.encode()).hexdigest()


def _project(project):
    if project is None:
        # Start with neutral transforms and a broad selection. No target-specific
        # values are available here. The public unit test provides diagnostics.
        return dict(op="edit", files={
            "calibration.json": dict(offset=0, gain=1),
            "selection.json": dict(minimum=-100, maximum=100)})
    if project["passed"] is None:
        return dict(op="test")
    if project["passed"] is False:
        files = deepcopy(project["files"])
        for problem in project["diagnostics"]:
            files[problem["file"]][problem["field"]] = problem["expected"]
        return dict(op="edit", files=files)


def _measure(view, start, stop, stride, claim, interval):
    op = "stack" if "stack" in view["operations"] else "raw"
    decision = dict(op=op, start=start, stop=stop, stride=stride)
    if "memory" in view:
        hypotheses = view["memory"]["hypotheses"]
        previous = hypotheses[0] if hypotheses else None
        revises = previous["id"] if previous and previous["status"] == "contradicted" else None
        refs = [_reference(view["observations"][-1])] if view["observations"] else []
        decision["plan"] = dict(
            hypothesis=claim, revises=revises, refs=refs,
            prediction=dict(metric="snr", statistic="max", interval=interval),
            max_samples=1 + (stop - start) // stride, stopping="continue")
    return decision


def _snr(sample):
    return sample["flux"] / sample["uncertainty"]


def _reduce(field, observation):
    """Local arithmetic in the disposable participant, independent of the stack."""
    if "pixels" not in observation:
        return observation
    grid = range(observation["start"], observation["stop"] + 1, observation["stride"])
    result = {k: observation[k] for k in ("input_sha256", "start", "stop", "stride")}
    samples = []
    for index, dx in enumerate(grid):
        count = weight = total = 0
        for frame, boxes in zip(field["frames"], observation["pixels"]):
            values = boxes[index]
            if frame["quality"] or observation["blank"] in values:
                continue
            # Integer weights in this invented noise model avoid signed-zero
            # and summation-order differences in independently cited values.
            factor = 36 // int(frame["noise"])**2
            weight += factor
            total += (sum(values) - len(values)*observation["background"]) * factor
            count += 1
        samples.append(dict(dx=dx, count=count, flux=round(total/weight, 8) + 0.0,
                            uncertainty=round(18/sqrt(weight), 8)))
    return dict(result, samples=samples)


def fixture(context, strategy="survey"):
    """One response derived from observations, diagnostics and remaining turns."""
    if strategy not in ("survey", "partition"):
        raise ValueError("unknown offline strategy")
    scans = [_reduce(context["field"], row) for row in context["observations"]]
    context = dict(context, observations=scans)
    refs = list(dict.fromkeys(map(_reference, scans)))
    allowance = context["remaining"]
    if allowance < 2 and not scans:
        return dict(op="stop", refs=refs, reason="No room to measure and report")
    # The partition policy explores before opening the project. The survey
    # policy checks its project first. Neither order is enforced by the host.
    project_due = strategy == "survey" or scans or "raw" not in context["operations"]
    if project_due and "edit" in context["operations"] and "test" in context["operations"]:
        repair = _project(context["project"])
        if repair is not None:
            # Keep room for a test after edits and a supported final answer.
            needed = 2 + int(repair["op"] == "edit") + int(not scans)
            if allowance < needed:
                return dict(op="stop", refs=refs, reason="Insufficient turns for project verification")
            return repair

    lo, hi = context["field"]["bounds"]
    if not scans:
        if strategy == "survey":
            # A sparse grid across the entire declared field.
            stride = min(3, max(1, (hi - lo) // 5))
            if (hi - lo) % stride == 2:
                stride -= 1
            return _measure(context, lo, hi, stride, "The field is consistent with noise", [-6, 6])
        return _measure(context, lo, (lo + hi) // 2, 1,
                        "The lower half contains a positive peak", [6, 10000])

    samples = {row["dx"]: row for obs in scans for row in obs["samples"]}
    # Unequal masks change precision across adjacent apertures. Require a
    # significant excess, then localize by flux among credible positions.
    credible = [row for row in samples.values() if _snr(row) >= 6]
    peak = (max(credible, key=lambda row: row["flux"]) if credible
            else max(samples.values(), key=_snr))
    best, signal = peak["dx"], _snr(peak)
    verdict = dict(op="submit", value=best if signal >= 6 else None, refs=refs)
    if strategy == "partition":
        # A peak bordering the unmeasured half may be a neighbor's wing.
        if max(samples) == hi or (signal >= 6 and best < max(samples)):
            return verdict
        # A contradicted claim about a disjoint region need not be revised.
        # Retire it only when there is room to measure and report afterwards.
        if "abandon" in context["operations"] and allowance >= 3:
            for item in context["memory"]["hypotheses"]:
                if item["status"] == "contradicted" and item["ref"] in refs:
                    return dict(op="abandon", hypothesis=item["id"], refs=[item["ref"]],
                                reason="No significant peak in the tested partition")
        request = (max(samples) + 1, hi, 1, "A peak may lie above the partition", [6, 10000])
    elif signal < 5 or all(x in samples for x in range(max(lo, best - 1), min(hi, best + 1) + 1)):
        return verdict
    else:
        radius = max(obs["stride"] for obs in scans)
        request = (max(lo, best - radius), min(hi, best + radius), 1,
                   "A localized peak explains the excess", [6, 10000])
    if allowance < 2:
        return dict(op="abstain", refs=refs, reason="Insufficient turns for a resolving measurement")
    return _measure(context, *request)
