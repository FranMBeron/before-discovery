"""Fixed two-offset engineering check on invented image arrays, with no labels."""
import json
import math
from pathlib import Path
from statistics import fmean, median

from ledger import digest, file_digest
from mock_provider import ScriptedProvider


_STATE = Path("scratch/state.json")


def _fields(obj, *keys):
    if type(obj) is not dict or obj.keys() != set(keys):
        raise ValueError("unexpected sky-pair fields")


def _check_direction(position):
    ra, dec = position["ra_deg"], position["dec_deg"]
    if (type(ra) not in (int, float) or not 0 <= ra < 360
            or type(dec) not in (int, float) or not -90 <= dec <= 90):
        raise ValueError("invalid sky-pair coordinates")


def _check_scene(scene):
    """Only five generated 25x25 planes and their unlabelled metadata are admitted."""
    _fields(scene, "schema", "wcs", "frames", "ephemeris")
    _fields(scene["wcs"], "ra_deg", "dec_deg", "scale_arcsec")
    _check_direction(scene["wcs"])
    scale = scene["wcs"]["scale_arcsec"]
    if type(scale) not in (int, float) or not 0.001 <= scale <= 3600:
        raise ValueError("invalid sky-pair scale")
    if (scene["schema"] != "synthetic-sky.v1"
            or any(type(items) is not list or len(items) != 5
                   for items in (scene["frames"], scene["ephemeris"]))):
        raise ValueError("expected a five-frame synthetic fixture")
    previous = -1
    for frame, point in zip(scene["frames"], scene["ephemeris"]):
        _fields(frame, "time_s", "pixels", "mask")
        _fields(point, "time_s", "ra_deg", "dec_deg")
        _check_direction(point)
        time = frame["time_s"]
        if (type(time) is not int or not previous < time <= 10**9
                or type(point["time_s"]) is not int or point["time_s"] != time):
            raise ValueError("expected ordered, aligned fixture times")
        previous = time
        for plane in (frame["pixels"], frame["mask"]):
            if (type(plane) is not list or len(plane) != 25
                    or any(type(row) is not list or len(row) != 25 for row in plane)):
                raise ValueError("expected a 25x25 plane")
        if (any(type(flag) is not bool for row in frame["mask"] for flag in row)
                or any(type(v) not in (float, int) or not -1e12 <= v <= 1e12
                       for row in frame["pixels"] for v in row)):
            raise ValueError("invalid fixture pixels or mask")


def _axes(position):
    """Line of sight and local east/north in a Cartesian unit sphere."""
    a = math.radians(position["ra_deg"])
    d = math.radians(position["dec_deg"])
    ca, sa = math.cos(a), math.sin(a)
    cd, sd = math.cos(d), math.sin(d)
    return (cd * ca, cd * sa, sd), (-sa, ca, 0), (-sd * ca, -sd * sa, cd)


def _raw(scene, dx):
    """Independent A baseline. Project with dot products and average each pixel."""
    sight, east, north = _axes(scene["wcs"])
    scale = math.radians(scene["wcs"]["scale_arcsec"] / 3600)
    registered = []
    for frame, point in zip(scene["frames"], scene["ephemeris"]):
        pixels, mask = frame["pixels"], frame["mask"]
        size = len(pixels)
        ray = _axes(point)[0]

        def dot(axis):
            return math.fsum(x * y for x, y in zip(ray, axis))

        distance = dot(sight)
        if distance <= 1e-12:
            raise ValueError("invalid fixture coordinates")
        x = round(size // 2 - dot(east) / (distance * scale)) + dx
        y = round(size // 2 + dot(north) / (distance * scale))
        if not (0 < x < size - 1 and 0 < y < size - 1):
            raise ValueError("incomplete aperture")
        clean = [v for row, flags in zip(pixels, mask) for v, bad in zip(row, flags) if not bad]
        if len(clean) < size * size / 2:
            raise ValueError("insufficient background")
        sky = median(clean)
        noise = 1.4826 * median(abs(v - sky) for v in clean)
        if noise <= 0:
            raise ValueError("invalid noise")
        registered.append((pixels, mask, x, y, sky, noise))

    flux = variance = 0.0
    for u in (-1, 0, 1):
        for v in (-1, 0, 1):
            samples = [(pixels[y+v][x+u] - sky, noise)
                       for pixels, mask, x, y, sky, noise in registered if not mask[y+v][x+u]]
            if len(samples) < 2:
                raise ValueError("insufficient unmasked samples")
            flux += fmean(value for value, _ in samples)
            variance += sum(noise ** 2 for _, noise in samples) / len(samples)**2
    return {"flux": flux, "uncertainty": math.sqrt(variance), "unit": "adu"}


def _flag(measurement):
    if (type(measurement) is not dict or measurement.keys() != {"flux", "uncertainty", "unit"}
            or measurement["unit"] != "adu"
            or any(type(measurement[k]) is not float or not math.isfinite(measurement[k])
                   for k in ("flux", "uncertainty"))
            or measurement["uncertainty"] <= 0):
        raise ValueError("invalid stack measurement")
    ratio = measurement["flux"] / measurement["uncertainty"]
    if not math.isfinite(ratio):
        raise ValueError("invalid signal-to-noise ratio")
    return int(ratio >= 15.0)


def run(request, record=None):
    """One trusted fixture, two scripted calls. Only C receives durable state."""
    _fields(request, "task", "session", "protocol_sha256", "route", "brief",
            "input_sha256", "inputs", "limits")
    scene = request["inputs"]
    _check_scene(scene)
    input_hash = digest(scene)
    route = request["route"]
    ceiling = request["limits"].get("tokens") if type(request["limits"]) is dict else None
    if (request["task"] != "sky-pair.v1" or route not in ("raw", "tools", "runtime")
            or type(ceiling) is not int or ceiling < (5 if route == "runtime" else 4)
            or input_hash != request["input_sha256"]):
        raise ValueError("invalid sky-pair fixture request")

    tools = runtime = None
    if route in ("tools", "runtime"):
        from synthetic_sky import sky_tools
        tools = sky_tools(scene)
    if route == "runtime":
        from harness.planning import Policy
        from harness.runtime import Runtime
        from sky_task import SkyDomain
        runtime = Runtime(_STATE, request["session"], request["protocol_sha256"],
                          tools, ceiling, Policy(2, 4096, 2), domain=SkyDomain())

    # Keep both prompts identical across arms. Full arrays stay outside the prompt.
    prompt = json.dumps({"brief": request["brief"], "input_sha256": input_hash}, sort_keys=True)
    provider = ScriptedProvider([{"dx": 6}, {"dx": 0}])
    measured = []
    charged = 0
    for dx in (6, 0):
        if runtime is not None:
            plan = runtime.reserve_next()
            if plan is None or plan.kind != "plan" or plan.tokens != 2:
                raise ValueError("missing planning reservation")
        reply, used = provider.propose(prompt, 2)
        if (type(used) is not int or used != 2 or type(reply) is not dict
                or digest(reply) != digest({"dx": dx})):
            raise ValueError("unexpected scripted reply")
        if record:
            record("provider", reply, used)
        charged += used
        if tools is None:
            measured.append(_raw(scene, reply["dx"]))
            if record:
                record("coding", reply, 0)
            continue

        action = dict(name="stack.v1", arguments=dict(input_sha256=input_hash, dx=reply["dx"], dy=0))
        if runtime is not None:
            context = map(json.loads, plan.payload["context"].splitlines())
            refs = [r["ref"] for r in context if r["type"] == "observation" and r["key"] == "tool-0"]
            if len(refs) != len(measured):
                raise ValueError("missing control observation")
            # Even a strong control signal must be followed by the nominal measurement.
            proposal = dict(action, refs=refs, max_tokens=1, stop="always" if measured else "continue",
                            prediction={"min_snr": 15.0, "unit": "adu"})
            runtime.submit(plan.action, used, proposal)
            work = runtime.reserve_next()
            if work is None or work.kind != "tool":
                raise ValueError("missing stack reservation")
            action = work.payload
        result = tools.execute(action["name"], action["arguments"])
        if record:
            record("tool", reply, 0)
        if runtime is not None:
            runtime.reconcile(work.action, 0, {"result": result})
        measured.append(result)

    if runtime is not None and (runtime.status != "complete" or runtime.remaining != ceiling - charged
                                or runtime.result != measured[1]):
        raise ValueError("unreconciled sky-pair receipt")
    report = dict(value=_flag(measured[1]), control=_flag(measured[0]))
    return dict(request_sha256=digest(request), simulated_tokens=charged,
                state_sha256=file_digest(_STATE) if runtime is not None else None,
                measurements=measured, report=dict(report, evidence_sha256=digest(report)))
