"""Invented moving-source images and stateless B/C operations.

Images are square arrays indexed [y][x], origin zero. A TAN projection with
negative RA scale maps the supplied ephemeris at each integer time to pixels.
Each operation requires input_sha256. project.v1, mask.v1 and background.v1
take a frame index. stack.v1 takes integer dx, dy in pixels, applied after
nearest-pixel projection. Its output is mean aperture flux per frame in ADU.
All operations are offline and use only the caller's frozen arrays and metadata.
"""
from copy import deepcopy
import math
from random import Random
from statistics import median

from ledger import digest, file_digest
from tool_registry import IntegerArgument, Operation, ToolRegistry


def _integer(value, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError("expected a bounded integer")


def _number(value, lo, hi):
    if type(value) not in (int, float) or not lo <= value <= hi:
        raise ValueError("expected a finite number in range")


def _fields(obj, *names):
    if (type(obj) is not dict or obj.keys() != set(names)
            or any(type(key) is not str for key in obj)):
        raise ValueError("unexpected synthetic image fields")


def _position(obj):
    _number(obj["ra_deg"], 0, 360)
    _number(obj["dec_deg"], -90, 90)
    if obj["ra_deg"] == 360:
        raise ValueError("RA must be less than 360 degrees")


def _validate(raw):
    _fields(raw, "schema", "wcs", "frames", "ephemeris")
    if type(raw["schema"]) is not str or raw["schema"] != "synthetic-sky.v1":
        raise ValueError("unknown image schema")
    wcs = raw["wcs"]
    _fields(wcs, "ra_deg", "dec_deg", "scale_arcsec")
    _position(wcs)
    _number(wcs["scale_arcsec"], 0.001, 3600)
    frames, track = raw["frames"], raw["ephemeris"]
    if (type(frames) is not list or not 2 <= len(frames) <= 32
            or type(track) is not list or len(track) != len(frames)):
        raise ValueError("one ephemeris point required for each frame")
    last_time, size = -1, None
    for frame, point in zip(frames, track):
        _fields(frame, "time_s", "pixels", "mask")
        _fields(point, "time_s", "ra_deg", "dec_deg")
        _position(point)
        _integer(frame["time_s"], last_time + 1, 10**9)
        last_time = frame["time_s"]
        _integer(point["time_s"], last_time, last_time)
        for key in ("pixels", "mask"):
            array = frame[key]
            if type(array) is not list:
                raise ValueError("expected a square array")
            if size is None:
                size = len(array)
                _integer(size, 11, 129)
            if len(array) != size or any(type(row) is not list or len(row) != size
                                          for row in array):
                raise ValueError("image shapes must match")
        for row in frame["pixels"]:
            for sample in row:
                _number(sample, -1e12, 1e12)
        if any(type(flag) is not bool for row in frame["mask"] for flag in row):
            raise ValueError("expected a boolean mask")


def _project(wcs, point, center):
    """Gnomonic projection, east left, north up, at a zero-based reference pixel."""
    delta = math.radians(point["ra_deg"] - wcs["ra_deg"])
    dec, dec0 = math.radians(point["dec_deg"]), math.radians(wcs["dec_deg"])
    c = math.cos(dec) * math.cos(delta)
    dot = math.sin(dec0) * math.sin(dec) + math.cos(dec0) * c
    if dot <= 1e-12:
        raise ValueError("direction outside the tangent hemisphere")
    factor = 1 / (dot * math.radians(wcs["scale_arcsec"] / 3600))
    return {"x": center - factor * math.cos(dec) * math.sin(delta),
            "y": center + factor * (math.cos(dec0) * math.sin(dec) - math.sin(dec0) * c)}


def make_scene(seed, *, injected=True, size=25, noise=1.0, dx=0, dy=0, frames=5, flux=30.0):
    """Generate arrays only. The caller separately keeps any evaluation labels.

    The supplied track moves one pixel per frame up to a bounded excursion
    and crosses RA zero. A separable 3x3 kernel has unit integrated weight.
    The same seed reproduces background, masked defects and metadata with
    or without an injection.
    """
    _integer(seed, -(2**63), 2**63 - 1)
    _integer(size, 11, 129)
    _integer(frames, 2, 32)
    _integer(dx, -64, 64)
    _integer(dy, -64, 64)
    _number(noise, 1e-6, 1e6)
    _number(flux, 0, 1e9)
    if type(injected) is not bool:
        raise ValueError("expected a boolean injection switch")
    # Random otherwise treats an integer seed and its negation identically.
    rng = Random(seed & (2**64 - 1))
    wcs = {"ra_deg": 359.9999, "dec_deg": -22.5, "scale_arcsec": 1.5}
    center = size // 2
    dec0 = math.radians(wcs["dec_deg"])
    step = math.radians(wcs["scale_arcsec"] / 3600)
    span = min(frames - 1, size - 5)
    images, track = [], []
    for i in range(frames):
        # Invert TAN along its horizontal axis. Positions come from metadata
        # alone, independent of the requested displacement and source amplitude.
        x = center - (span + 1) // 2 + round(i * span / (frames - 1))
        east = (center - x) * step
        track.append({"time_s": i,
                      "ra_deg": (wcs["ra_deg"] + math.degrees(math.atan2(east, math.cos(dec0)))) % 360,
                      "dec_deg": math.degrees(math.atan2(math.sin(dec0), math.hypot(math.cos(dec0), east)))})
        a, b = x + dx, center + dy
        if not (1 <= a < size - 1 and 1 <= b < size - 1):
            raise ValueError("injection aperture outside the detector")
        pixels = [[rng.gauss(100 + i, noise) for _ in range(size)] for _ in range(size)]
        mask = [[False] * size for _ in range(size)]
        pixels[0][0], mask[0][0] = 1e10, True
        if injected:
            for j, wy in enumerate((1, 2, 1)):
                for k, wx in enumerate((1, 2, 1)):
                    pixels[b+j-1][a+k-1] += flux * wy * wx / 16
        images.append({"time_s": i, "pixels": pixels, "mask": mask})
    return {"schema": "synthetic-sky.v1", "wcs": wcs, "frames": images, "ephemeris": track}


def sky_tools(raw) -> ToolRegistry:
    """Bind versioned operations to a private snapshot of a verified scene."""
    _validate(raw)
    scene = deepcopy(raw)
    frames = scene["frames"]
    size = len(frames[0]["pixels"])

    def project(frame):
        return _project(scene["wcs"], scene["ephemeris"][frame], size // 2)

    def masked(frame):
        f = frames[frame]
        return {"pixels": [[None if bad else v for v, bad in zip(row, flags)]
                           for row, flags in zip(f["pixels"], f["mask"])]}

    def background(frame):
        values = [v for row in masked(frame)["pixels"] for v in row if v is not None]
        if len(values) < size * size / 2:
            raise ValueError("insufficient unmasked background")
        level = median(values)
        sigma = 1.4826 * median(abs(v - level) for v in values)
        if sigma <= 0:
            raise ValueError("degenerate background noise")
        return {"background": level, "sigma": sigma, "unit": "adu"}

    def stack(dx, dy):
        # Register 3x3 cutouts before coaddition. Require full geometric
        # coverage and at least two unmasked samples per coadded pixel.
        bins = [[] for _ in range(9)]
        for i, f in enumerate(frames):
            p = project(i)
            x, y = round(p["x"]) + dx, round(p["y"]) + dy
            if not (1 <= x < size - 1 and 1 <= y < size - 1):
                raise ValueError("aperture crosses detector edge")
            sky = background(i)
            for j, samples in enumerate(bins):
                u, v = x + j % 3 - 1, y + j // 3 - 1
                if not f["mask"][v][u]:
                    samples.append((f["pixels"][v][u] - sky["background"], sky["sigma"]))
        if any(len(samples) < 2 for samples in bins):
            raise ValueError("insufficient unmasked aperture coverage")
        # Independent-pixel noise estimate, conditional on the fitted sky.
        # This fixture does not model photon statistics or sky-fit covariance.
        flux = math.fsum(value / len(samples) for samples in bins for value, _ in samples)
        sigma = math.hypot(*(s / len(samples) for samples in bins for _, s in samples))
        if sigma <= 0:
            raise ValueError("stack uncertainty below floating-point resolution")
        if not math.isfinite(flux / sigma):
            raise ValueError("non-finite stack signal-to-noise ratio")
        return {"flux": flux, "uncertainty": sigma, "unit": "adu"}

    index = (IntegerArgument("frame", 0, len(frames) - 1),)
    offsets = (IntegerArgument("dx", -64, 64), IntegerArgument("dy", -64, 64))
    return ToolRegistry(digest(scene), [
        Operation("project.v1", index, project),
        Operation("mask.v1", index, masked),
        Operation("background.v1", index, background),
        Operation("stack.v1", offsets, stack),
    ], implementation_sha256=file_digest(__file__))
