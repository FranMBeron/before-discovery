"""Generated FITS fields and an arm-blind verifier for offline engineering.

The only accepted format is this fixture's canonical, uncompressed, signed
16-bit FITS primary cube. Pixel coordinates are zero based. No file paths,
external metadata, IERS data, participant text or general FITS loader.
"""
from array import array
from hashlib import sha256
from math import sqrt
from random import Random
import re
from statistics import median
from struct import unpack_from
import sys

from ledger import digest


_LOW, _HIGH = -12, 12
_GRID = range(_LOW, _HIGH + 1)
_BLANK = -32768
_SKY = 3000
_HEADER = 5760
_SIZE = 256 * 1024


def schema(tools):
    """Common task definition. The registered tool is optional for B and C."""
    if type(tools) is not bool:
        raise ValueError("expected tool permission")
    scan = "Integer start, stop (inclusive, within bounds), stride (1..25). "
    ops = dict(raw=scan + "Read raw 3x3 boxes by frame then displacement in row-major order. "
                          "Includes background and BLANK metadata. Use the local array program.",
               submit="Integer value = target x shift in pixels, null = absent. "
                      "refs = distinct SHA-256 digests of measurement results. "
                      "Cite the submitted shift or, for absence, cover every "
                      "possible shift within one pixel.")
    if tools:
        ops["stack"] = scan + ("field_stack.v1, inverse-variance coaddition. Samples give dx, "
                               "flux in adu, uncertainty and usable frame count.")
    return ops


def validate(decision, tools=True):
    if (type(decision) is not dict or type(decision.get("op")) is not str
            or decision["op"] not in schema(tools)):
        raise ValueError("unknown field operation")
    if decision["op"] == "submit":
        if decision.keys() != {"op", "value", "refs"}:
            raise ValueError("invalid submission fields")
        value, refs = decision["value"], decision["refs"]
        if (value is not None and (type(value) is not int or value not in _GRID)
                or type(refs) is not list or not 1 <= len(refs) <= 64
                or not all(type(h) is str and re.fullmatch("[a-f0-9]{64}", h) for h in refs)
                or len(set(refs)) != len(refs)):
            raise ValueError("invalid submission or citations")
    elif (decision.keys() != {"op", "start", "stop", "stride"}
          or any(type(decision[k]) is not int for k in ("start", "stop", "stride"))
          or not _LOW <= decision["start"] <= decision["stop"] <= _HIGH
          or not 1 <= decision["stride"] <= len(_GRID)):
        raise ValueError("invalid measurement bounds")


def _header(h, w, frames, body):
    def card(name, value):
        field = f"'{value}'" if type(value) is str else f"{value:>20}"
        return f"{name:<8}= {field}".ljust(80)

    text = "SIMPLE  =                    T".ljust(80)
    text += card("BITPIX", 16) + card("NAXIS", 3)
    text += card("NAXIS1", w) + card("NAXIS2", h) + card("NAXIS3", len(frames))
    text += card("BLANK", _BLANK) + card("BKG", _SKY) + card("BUNIT", "adu")
    text += card("PXSHA256", sha256(body).hexdigest())
    for i, frame in enumerate(frames):
        for name in ("t", "x", "y", "noise", "quality"):
            text += card(f"{name.upper()}{i}", int(frame[name]))
    return (text + "END").ljust(_HEADER).encode("ascii")


def _swap(pixels):
    if sys.byteorder == "little":
        pixels.byteswap()


def generate(seed, block):
    """Two hidden negatives and four distinct injection positions per cycle."""
    if (type(seed) is not int or not 0 <= seed < 2**32
            or type(block) is not int or not 0 <= block < 6):
        raise ValueError("invalid synthetic field")
    labels = Random(f"held-out-labels-v1:{seed}")
    shifts = [None, None] + labels.sample(_GRID, 4)
    labels.shuffle(shifts)
    dx = shifts[block]
    amplitude = Random(f"flux-v1:{seed}:{block}").randint(12, 17) if dx is not None else 0
    rng = Random(f"field-pixels-v1:{seed}:{block}")
    h, w, count = rng.randint(32, 48), rng.randint(60, 84), rng.randint(6, 10)
    times = [0]
    for _ in range(count - 1):
        times.append(times[-1] + rng.randint(1, 4))
    vx, vy = rng.choice((-1, 1)) * rng.randint(5, 12), rng.randint(-4, 4)
    bad, gap = rng.sample(range(count), 2)
    pixels, frames = array("h"), []
    for i, t in enumerate(times):
        phase = t / times[-1] - 0.5
        x, y = w//2 + round(vx * phase), h//2 + round(vy * phase)
        noise = rng.randint(1, 3)
        frames.append(dict(t=t, x=x, y=y, noise=noise, quality=int(i == bad)))
        image = array("h", (round(rng.gauss(_SKY, noise)) for _ in range(h*w)))
        # Two unrelated moving objects remain visible in every negative.
        objects = [(w//3 + i, y + 9, 15), (2*w//3 - i, y - 9, 21)]
        if dx is not None:
            objects.append((x + dx, y, amplitude))
        for u, v, strength in objects:
            for j in (-1, 0, 1):
                for k in (-1, 0, 1):
                    image[(v+j)*w + u+k] += strength * (2-abs(j)) * (2-abs(k))
        if i == gap:
            # Position independent of the answer. BLANK excludes that aperture.
            image[y*w + x + rng.choice(_GRID)] = _BLANK
        pixels.extend(image)
    _swap(pixels)
    body = pixels.tobytes()
    raw = _header(h, w, frames, body) + body + bytes(-len(body) % 2880)
    return raw, dict(input_sha256=sha256(raw).hexdigest(), dx=dx,
                     injected_flux=float(16*amplitude) if dx is not None else None)


def public(raw):
    """Decode and verify just the generated cube's bounded FITS dialect."""
    if type(raw) is not bytes or not _HEADER < len(raw) <= _SIZE or len(raw) % 2880:
        raise ValueError("invalid cube size")

    def number(card):
        return int(raw[80*card+10:80*card+30])

    w, h, n = map(number, (3, 4, 5))
    if not (60 <= w <= 84 and 32 <= h <= 48 and 6 <= n <= 10):
        raise ValueError("invalid cube shape")
    frames = []
    for i in range(n):
        t, x, y, noise, quality = map(number, range(10+5*i, 15+5*i))
        previous = frames[-1]["t"] if frames else None
        if ((t != 0 if previous is None else not 1 <= t-previous <= 4)
                or not 14 <= x < w-14 or not 6 <= y < h-6
                or noise not in (1, 2, 3) or quality not in (0, 1)):
            raise ValueError("invalid exposure metadata")
        frames.append(dict(t=t, x=x, y=y, noise=float(noise), quality=quality))
    size = 2*n*w*h
    body = raw[_HEADER:_HEADER+size]
    if (len(body) != size or raw[_HEADER+size:] != bytes(-size % 2880)
            or raw[:_HEADER] != _header(h, w, frames, body)
            or sum(r["quality"] for r in frames) != 1):
        raise ValueError("invalid FITS manifest or pixels")
    return dict(input_sha256=sha256(raw).hexdigest(), shape=[h, w], unit="adu",
                bounds=[_LOW, _HIGH], frames=frames)


def _flux(value):
    # Canonicalize signed zero before hashing independent reductions.
    return round(value, 8) + 0.0


def _rectangle(pixels, info, grid):
    """A trusted, ordinary array program. No domain tool or scoring key."""
    h, w = info["shape"]
    for dx in grid:
        weight = total = count = 0
        for i, frame in enumerate(info["frames"]):
            if frame["quality"]:
                continue
            center = (i*h + frame["y"])*w + frame["x"] + dx
            box = [pixels[center + row*w + col] for row in (-1, 0, 1) for col in (-1, 0, 1)]
            if _BLANK in box:
                continue
            factor = 36 // int(frame["noise"])**2
            total += (sum(box) - 9*_SKY) * factor
            weight += factor
            count += 1
        if not count:
            raise ValueError("missing pixels")
        yield dict(dx=dx, flux=_flux(total/weight),
                   uncertainty=round(18/sqrt(weight), 8), count=count)


def _stack(pixels, info, grid):
    """Registered B/C tool. Collapse each strip before weighted coaddition."""
    h, w = info["shape"]
    sums, weights, counts = [0]*len(grid), [0]*len(grid), [0]*len(grid)
    for i, frame in enumerate(info["frames"]):
        if frame["quality"]:
            continue
        mid = i*h*w + frame["y"]*w + frame["x"]
        columns = {}
        for k in range(grid[0]-1, grid[-1]+2):
            column = pixels[mid+k-w:mid+k+w+1:w]
            if _BLANK not in column:
                columns[k] = sum(column) - 3*_SKY
        precision = 1 / (9 * frame["noise"]**2)
        for j, dx in enumerate(grid):
            if dx-1 in columns and dx in columns and dx+1 in columns:
                sums[j] += precision * (columns[dx-1] + columns[dx] + columns[dx+1])
                weights[j] += precision
                counts[j] += 1
    for dx, value, precision, n in zip(grid, sums, weights, counts):
        if not n:
            raise ValueError("missing pixels")
        yield dict(dx=dx, flux=_flux(value/precision),
                   uncertainty=round(precision**-0.5, 8), count=n)


def _request(decision):
    validate(decision)
    if decision["op"] == "submit":
        raise ValueError("expected a measurement")
    return range(decision["start"], decision["stop"]+1, decision["stride"])


def _result(info, decision, samples):
    return dict(input_sha256=info["input_sha256"], start=decision["start"],
                stop=decision["stop"], stride=decision["stride"], samples=list(samples))


def windows(raw, decision):
    """Expose bounded unprocessed cutouts from the common read-only input.

    Return all requested pixels, including bad exposures and BLANKs. No
    coaddition, calibration, weights, model prediction or detection metric.
    """
    grid = _request(decision)
    if decision["op"] != "raw":
        raise ValueError("raw input only")
    info = public(raw)
    h, w = info["shape"]
    pixels = []
    for i, frame in enumerate(info["frames"]):
        center = (i*h + frame["y"])*w + frame["x"]
        boxes = []
        for dx in grid:
            box = []
            for y in (-1, 0, 1):
                begin = _HEADER + 2*(center + dx + y*w - 1)
                box.extend(unpack_from(">hhh", raw, begin))
            boxes.append(box)
        pixels.append(boxes)
    return dict(input_sha256=info["input_sha256"], start=decision["start"], stop=decision["stop"],
                stride=decision["stride"], pixels=pixels, background=_SKY, blank=_BLANK)


def replay_windows(raw, decision):
    """Reconstruct crops independently from the FITS array without worker calls."""
    grid = _request(decision)
    if decision["op"] != "raw":
        raise ValueError("raw input only")
    info = public(raw)
    h, w = info["shape"]
    cube = array("h")
    cube.frombytes(raw[_HEADER:_HEADER+2*h*w*len(info["frames"])])
    _swap(cube)
    frames = []
    for index, meta in enumerate(info["frames"]):
        row = (index*h + meta["y"])*w + meta["x"]
        frames.append([[cube[row + dx + y*w + x] for y in (-1, 0, 1) for x in (-1, 0, 1)]
                       for dx in grid])
    return dict(input_sha256=info["input_sha256"], start=decision["start"], stop=decision["stop"],
                stride=decision["stride"], pixels=frames, background=_SKY, blank=_BLANK)


def observe(raw, decision):
    """After an external grant. Omit the route from all scoring evidence."""
    grid = _request(decision)
    info = public(raw)
    h, w = info["shape"]
    pixels = array("h")
    pixels.frombytes(raw[_HEADER:_HEADER+2*h*w*len(info["frames"])])
    _swap(pixels)
    program = _rectangle if decision["op"] == "raw" else _stack
    return _result(info, decision, program(pixels, info, grid))


def _reference(raw, info, dx, dy=0, amplitude=0, half=None):
    """Independent scalar reconstruction from big-endian bytes."""
    height, width = info["shape"]
    values, weights = [], []
    for i, row in enumerate(info["frames"]):
        if row["quality"] or (half is not None and (i >= len(info["frames"])//2) != half):
            continue
        aperture = []
        for y in range(-1, 2):
            for x in range(-1, 2):
                pos = (i*height + row["y"] + dy+y)*width + row["x"] + dx+x
                pixel = unpack_from(">h", raw, _HEADER + 2*pos)[0]
                if pixel != _BLANK:
                    aperture.append(pixel + amplitude*(2-abs(x))*(2-abs(y)) - _SKY)
        if len(aperture) == 9:
            weights.append(1 / row["noise"]**2)
            values.append(sum(aperture)*weights[-1])
    if not weights:
        raise ValueError("missing reference pixels")
    return dict(dx=dx, flux=_flux(sum(values)/sum(weights)),
                uncertainty=round(3/sqrt(sum(weights)), 8), count=len(weights))


def replay(raw, decision):
    grid = _request(decision)
    info = public(raw)
    return _result(info, decision, (_reference(raw, info, dx) for dx in grid))


def _evidence(info, reference, observations):
    if observations is None or observations == []:
        return None, {}
    if type(observations) is not list or len(observations) > 64:
        return False, {}
    citations = {}
    for row in observations:
        if type(row) is not dict or row.keys() != {"input_sha256", "start", "stop", "stride", "samples"}:
            return False, {}
        scan = dict(op="raw", start=row["start"], stop=row["stop"], stride=row["stride"])
        try:
            grid = _request(scan)
            expected = _result(info, scan, (reference[k] for k in grid))
            if (type(row["samples"]) is not list or len(row["samples"]) != len(grid)
                    or row != expected or digest(row) != digest(expected)):
                return False, {}
        except ValueError:
            return False, {}
        citations[digest(expected)] = grid
    return True, citations


def _snr(sample):
    return sample["flux"] / sample["uncertainty"]


def score(raw, key, observations, decision):
    """Blindly remeasure every receipt and check held-out labels and controls."""
    validate(decision)
    if decision["op"] != "submit":
        raise ValueError("expected submission")
    info = public(raw)
    if (type(key) is not dict or key.keys() != {"input_sha256", "dx", "injected_flux"}
            or key["input_sha256"] != info["input_sha256"]
            or (key["dx"] is None and key["injected_flux"] is not None)
            or (key["dx"] is not None and (type(key["dx"]) is not int or key["dx"] not in _GRID
                or type(key["injected_flux"]) is not float or key["injected_flux"] not in range(192, 273, 16)))):
        raise ValueError("invalid hidden key")
    reference = {k: _reference(raw, info, k) for k in _GRID}
    verified, citations = _evidence(info, reference, observations)
    refs = decision["refs"]
    covered = {k for ref in refs for k in citations.get(ref, ())}
    value = decision["value"]
    present = value is not None
    sufficient = (value in covered if present else
                  all(any(abs(x-y) <= 1 for y in covered) for x in _GRID))
    # Different masks can give a neighboring aperture a higher S/N. Test
    # significance at the submitted displacement, not a prescribed estimator.
    detection = (_snr(reference[value]) >= 7 if present else
                 all(_snr(sample) < 7 for sample in reference.values()))
    label = key["dx"]
    halves = [_snr(_reference(raw, info, value, half=k)) for k in (False, True)] if present else []
    # Re-run the pixel calculation with held-out artificial sources and
    # paired null apertures. No arithmetic perturbation of a reported flux.
    alarms, recoveries = 0, []
    for dy in (-4, 4):
        for dx in _GRID:
            base = _reference(raw, info, dx, dy)
            alarms += int(abs(_snr(base)) >= 7)
            planted = _reference(raw, info, dx, dy, amplitude=5)
            recoveries.append((planted["flux"] - base["flux"])/80)
    checks = dict(replay=verified is True, citations=all(h in citations for h in refs),
                  coverage=sufficient, displacement=value == label,
                  detection=detection, halves=all(s > 3 for s in halves),
                  flux=label is None or abs(reference[label]["flux"] - key["injected_flux"])
                  <= 7 * reference[label]["uncertainty"], negatives=not alarms,
                  recovery=all(0.95 <= v <= 1.05 for v in recoveries))
    failures = [name for name, ok in checks.items() if not ok]
    category = ("T" if label == value else "F") + ("P" if present else "N")
    return dict(passed=not failures, failures=failures, replay_success=verified,
                classification=category if verified else None,
                validated_detections=int(not failures and present),
                false_positives=alarms + int(category == "FP") if verified else None,
                control_false_positives=alarms, usable_offsets=len(recoveries),
                injections=len(recoveries), median_recovery=median(recoveries),
                halves=halves)
