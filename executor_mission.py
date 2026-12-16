"""Controller bridge for a fixed six-image, generated FITS exercise.

Only the raw delivery is staged. The controller owns this module, the generator,
the scoring key and the blind verifier. No network, model, path or code input.
Participants request a signed pixel offset relative to a public nominal track.
"""
from dataclasses import asdict, replace
from hashlib import sha256
from io import BytesIO
import json
from math import isfinite

from acquisition import Query, freeze_inputs, offline_coordinates


PROBES = (2, -2)
ANSWERS = (-4, 0, 4)
# Public rectangle centers for the prewritten array program on this fixed grid.
# They contain neither the planted displacement nor the presence of an injection.
_BOXES = {
    "nominal": ((56, 70), (62, 70), (67, 70), (73, 70), (78, 70), (84, 71)),
    "reverse": ((84, 70), (79, 70), (73, 70), (67, 70), (61, 70), (56, 70)),
    "minus4": ((40, 70), (46, 71), (51, 71), (57, 70), (62, 70), (68, 70)),
    "plus4": ((72, 70), (78, 70), (83, 69), (89, 70), (94, 71), (100, 71)),
}


def generate(seed, block):
    """Serialize a bounded JSON preamble followed by six unmodified FITS files."""
    from mission_fixture import fake_delivery
    if (type(seed) is not int or not 0 <= seed < 2**32
            or type(block) is not int or not 0 <= block < 6):
        raise ValueError("invalid invented scene")
    dx = (4, -4, 0, -4, 4, 0)[block] * (1 if seed % 2 else -1)
    query, table, coverage, frames = fake_delivery(
        (seed + block) % 2**32, injected=bool(dx), offset=(dx, 0), frames=6)
    header = dict(query=asdict(query), table=table, coverage=coverage,
                  frames=[sha256(f).hexdigest() for f in frames])
    raw = json.dumps(header, sort_keys=True, allow_nan=False).encode() + b"\n" + b"".join(frames)
    return raw, dict(input_sha256=sha256(raw).hexdigest(), dx=dx)


def _unpack(raw):
    if type(raw) is not bytes or not 1 <= len(raw) <= 1_000_000:
        raise ValueError("expected an invented FITS bundle")
    line, sep, body = raw.partition(b"\n")
    if not sep or len(line) > 8192 or not body or len(body) % (6 * 2880):
        raise ValueError("invalid FITS bundle length")
    info = json.loads(line)
    size = len(body) // 6
    frames = tuple(body[i:i+size] for i in range(0, len(body), size))
    if (type(info) is not dict or info.keys() != {"query", "table", "coverage", "frames"}
            or info["frames"] != [sha256(f).hexdigest() for f in frames]
            or not all(f.startswith(b"SIMPLE  =") for f in frames)):
        raise ValueError("invalid FITS bundle manifest")
    return info, frames


def _inputs(info, frames):
    return freeze_inputs(Query(**info["query"]), info["table"], info["coverage"], frames)


def _array_program(frames, dx):
    """A's trusted, fixed rectangle arithmetic over raw FITS pixels and headers.

    The program assumes this fixture's public shape and interior unmasked
    windows. It has no tool registry, track projection or evaluator access.
    """
    with offline_coordinates():
        from astropy.io import fits
        import numpy as np
        arrays = []
        for raw in frames:
            with fits.open(BytesIO(raw), memmap=False) as hdus:
                arrays.append((hdus[0].header, hdus[0].data, hdus[1].data))

    def reduce_boxes(name, half):
        records, patches, weights = [], [], []
        indices = (range(6), range(3), range(3, 6))[half]
        for i in indices:
            h, image, mask = arrays[i]
            u, y = _BOXES[name][i]
            x = u + dx
            row = dict(product=h["PRODUCT"], x=x, y=y, flux=None, background=None,
                       weight=None, excluded=None)
            records.append(row)
            if h["QUALITY"]:
                row["excluded"] = "quality"
                continue
            window = np.s_[y-4:y+5, x-4:x+5]
            if mask[window].any():
                raise ValueError("unexpected masked fixture rectangle")
            data = image[window].astype(float)
            level = float((data.sum() - data[2:7, 2:7].sum()) / 56)
            patch = data[3:6, 3:6] - level
            weight = 1 / ((9 + 81 / 56) * h["READNOIS"]**2)
            row.update(flux=float(patch.sum()), background=level, weight=weight)
            patches.append(patch)
            weights.append(weight)
        result = np.average(patches, axis=0, weights=weights)
        total = float(result.sum())
        center = None
        if total > 0:
            center = [float(np.dot(result.sum(axis=k), [-1, 0, 1]) / total) for k in (0, 1)]
        return dict(unit="adu", frames=records, stack=result.tolist(), flux=total,
                    uncertainty=sum(weights)**-0.5, centroid=center)

    return reduce_boxes


def _registered_program(inputs, dx):
    from mission_tools import mission_tools
    registry = mission_tools(inputs, inputs.sha256)

    def stack(name, half):
        shift = {"nominal": 0, "reverse": 0, "minus4": -4, "plus4": 4}[name]
        return registry.execute("mission_stack.v1", dict(
            input_sha256=registry.input_sha256, dx=dx, dy=0, day_shift=shift,
            reverse=int(name == "reverse"), half=half))

    return stack


def _decision(decision, operations, offsets):
    if (type(decision) is not dict or decision.keys() != {"op", "value"}
            or type(decision["op"]) is not str or decision["op"] not in operations
            or type(decision["value"]) is not int or decision["value"] not in offsets):
        raise ValueError("invalid mission action")
    return decision["value"]


def observe(raw, decision):
    """Execute an externally authorized raw program or the shared B/C operation."""
    dx = _decision(decision, ("raw", "stack"), PROBES + ANSWERS)
    info, frames = _unpack(raw)
    run = (_array_program(frames, dx) if decision["op"] == "raw"
           else _registered_program(_inputs(info, frames), dx))
    nominal = run("nominal", 0)
    packet = None
    if dx in ANSWERS:
        packet = dict(nominal=nominal, halves=[run("nominal", k) for k in (1, 2)],
                      wrong_time={k: run(k, 0) for k in ("reverse", "minus4", "plus4")})
    return dict(input_sha256=sha256(raw).hexdigest(), dx=dx, unit="adu", packet=packet,
                flux=nominal["flux"], uncertainty=nominal["uncertainty"])


def choose(observations):
    """Fixture planning rule. Only the selected two summaries are required."""
    if type(observations) is not list or len(observations) != 2:
        raise ValueError("two different probes required")
    values = {}
    for row in observations:
        if (type(row) is not dict or type(row.get("dx")) is not int
                or row["dx"] not in PROBES or row["dx"] in values
                or not all(type(row.get(k)) in (int, float) and abs(row[k]) < 1e20
                           for k in ("flux", "uncertainty")) or row["uncertainty"] <= 0):
            raise ValueError("invalid probe evidence")
        values[row["dx"]] = row["flux"] / row["uncertainty"]
        if not isfinite(values[row["dx"]]):
            raise ValueError("invalid probe ratio")
    best = max(PROBES, key=values.get)
    return 2 * best if values[best] >= 3 else 0


def score(raw, truth, observations, decision):
    """Replay a blinded submission independently of both participant programs.

    The submitted offset translates the reference WCS before replay. The truth
    never selects an aperture. It is used to grade the submitted displacement
    and whether a detection was claimed, including an explicit empty answer.
    """
    from mission_check import evaluate, _consistent, _reference, _trajectories
    dx = _decision(decision, ("submit",), ANSWERS)
    ref = sha256(raw).hexdigest()
    if (type(truth) is not dict or truth.keys() != {"input_sha256", "dx"}
            or truth["input_sha256"] != ref or type(truth["dx"]) is not int
            or truth["dx"] not in ANSWERS):
        raise ValueError("missing or mismatched scoring key")
    inputs = _inputs(*_unpack(raw))
    present = type(observations) is list and len(observations) == 3
    packet = None
    consistent = True
    if present:
        path = _trajectories(inputs)["nominal"]
        for row, offset in zip(observations, PROBES + (dx,)):
            expected = _reference(inputs.exposures, path, (offset, 0))
            if type(row) is not dict or "packet" not in row:
                consistent = False
                break
            summary = row.copy()
            packet = summary.pop("packet")
            if ((offset in PROBES and packet is not None)
                    or not _consistent(dict(input_sha256=ref, dx=offset, unit="adu",
                                            flux=expected["flux"], uncertainty=expected["uncertainty"]),
                                       summary)):
                consistent = False
                break
    shifted = replace(inputs, exposures=tuple(
        replace(e, crpix=(e.crpix[0] + dx, e.crpix[1])) for e in inputs.exposures))
    planted = truth["dx"] != 0
    report = evaluate(shifted, shifted.sha256, packet if consistent else None, injected=planted)
    failures = report["failures"]
    if dx != truth["dx"]:
        failures.append("displacement")
    alarms = report["control_false_positives"]
    replay = report["replay_success"] if consistent else False
    claim = ("T" if planted == bool(dx) else "F") + ("P" if dx else "N")
    localized = ("FP" if dx and dx != truth["dx"] else claim)
    return dict(passed=not failures, failures=failures, replay_success=replay,
                classification=localized if replay else None, submitted_classification=claim,
                validated_detections=int(not failures and planted),
                false_positives=None if alarms is None else alarms + int(localized == "FP"),
                control_false_positives=alarms, usable_offsets=report["usable_offsets"],
                median_recovery=report["median_recovery"], injections=len(report["injections"]),
                centroid_error=report["centroid_error"],
                wrong_time={k: row["score"] for k, row in report["wrong_time"].items()})
