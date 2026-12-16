"""Controller-side oracle for one fixed geometry of invented 25x25 images.

The supplied coordinates were generated from the integer centers below.
No arm receives labels, reference measurements or this module. The oracle
never calls a registered operation, worker or planner.
"""
import json
import math
from statistics import median

from ledger import digest


def reference(inputs, offsets=(6, 0)):
    """Independently add each aligned aperture after subtracting its own sky."""
    frames = inputs["frames"]
    if len(frames) != 5:
        raise ValueError("expected the fixed five-frame fixture")
    fluxes = [[] for _ in offsets]
    variances = []
    for i, frame in enumerate(frames):
        pixels, mask = frame["pixels"], frame["mask"]
        values = [x for row, flags in zip(pixels, mask) for x, flag in zip(row, flags) if not flag]
        level = median(values)
        sigma = 1.4826 * median(abs(x - level) for x in values)
        variances.append(9 * sigma**2)
        for values, dx in zip(fluxes, offsets):
            # The generated centers move from (10,12) to (14,12).
            center = 10 + i + dx
            if not 1 <= center <= 23:
                raise ValueError("oracle aperture outside frame")
            for y in range(11, 14):
                if any(mask[y][center-1:center+2]):
                    raise ValueError("unexpected masked oracle aperture")
                values.extend(x - level for x in pixels[y][center-1:center+2])
    uncertainty = math.sqrt(sum(variances)) / len(frames)
    return [dict(unit="adu", flux=math.fsum(v) / len(frames), uncertainty=uncertainty)
            for v in fluxes]


def decisions(measurements):
    control, nominal = [int(m["flux"] / m["uncertainty"] >= 15) for m in measurements]
    values = dict(control=control, value=nominal)
    return dict(values, evidence_sha256=digest(values))


def validate_measurements(inputs, packet):
    actual = packet["measurements"]
    if type(actual) is not list or len(actual) != 2:
        raise ValueError("expected two aperture measurements")
    for row, expected in zip(actual, reference(inputs)):
        if (type(row) is not dict or row.keys() != expected.keys() or row["unit"] != "adu"
                or any(type(row[k]) is not float or not math.isfinite(row[k])
                       or not math.isclose(row[k], expected[k], rel_tol=1e-10, abs_tol=1e-7)
                       for k in ("flux", "uncertainty"))
                or row["uncertainty"] <= 0):
            raise ValueError("aperture disagrees with independent replay")
    if digest(decisions(actual)) != digest(packet["report"]):
        raise ValueError("decision disagrees with submitted measurements")


def verify_checkpoint(path, request, packet):
    """Check C's exact fixed two-proposal script and charges without dispatch."""
    from harness.planning import Policy
    from harness.runtime import Runtime
    from sky_task import SkyDomain
    from synthetic_sky import sky_tools

    limit = request["limits"]["tokens"]
    recovered = Runtime(path, request["session"], request["protocol_sha256"],
                        sky_tools(request["inputs"]), limit, Policy(2, 4096, 2),
                        domain=SkyDomain(), resume=True)
    history = recovered.records
    if (recovered.status != "complete" or recovered.remaining != limit - 4
            or [row["used"] for row in history] != [2, 0, 2, 0]):
        raise ValueError("invalid image worker history")
    first = [item["ref"] for item in map(json.loads, recovered.context.splitlines())
             if item["key"] == "tool-0"]
    if len(first) != 1:
        raise ValueError("missing control reference")
    for i, dx in enumerate((6, 0)):
        expected = dict(name="stack.v1", arguments=dict(input_sha256=request["input_sha256"], dx=dx, dy=0),
                        prediction=dict(min_snr=15.0, unit="adu"), max_tokens=1,
                        stop="always" if i else "continue", refs=first if i else [])
        work = history[2*i+1]
        if (digest(work["proposal"]) != digest(expected)
                or digest(work["receipt"]) != digest({"result": packet["measurements"][i]})):
            raise ValueError("image checkpoint differs from scripted actions or outcome")
