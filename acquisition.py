"""Offline contract for *invented* spacecraft ephemerides and FITS cutouts.

There is no client, URL, credential or input path. Only trusted fixture bytes
are accepted. Freeze decoded arrays, headers, query and response fingerprints
before exposing them. The caller retains the independent manifest commitment.
"""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
from io import BytesIO
import math

from archives import parse_coverage, parse_horizons, _time
from ledger import digest


@contextmanager
def offline_coordinates():
    from astropy.utils import data
    with data.conf.set_temp("allow_internet", False):
        from astropy.utils import iers
        with iers.conf.set_temp("auto_download", False):
            yield


@dataclass(frozen=True)
class Query:
    start: str
    step_minutes: int
    count: int
    exposures: int
    orbit_sigma_arcsec: float
    registration_sigma_px: float
    later_observations: bool
    target: str = "2026 ED138"
    observer: str = "TESS (-95)"
    frame: str = "ICRF"
    time_scale: str = "UT"
    calibration: str = "FAKE-CAL-1"
    sector: int = 12
    camera: int = 1

    def __post_init__(self):
        if (any(type(n) is not int or not 1 <= n <= 100000
                for n in (self.step_minutes, self.count, self.exposures, self.camera, self.sector))
                or self.count < 2 or self.exposures < 4
                or any(type(s) is not float or not 0 < s <= 100
                       for s in (self.orbit_sigma_arcsec, self.registration_sigma_px))
                or type(self.later_observations) is not bool):
            raise ValueError("expected bounded cadence, uncertainties and orbit provenance")
        _time(self.start)


@dataclass(frozen=True)
class Exposure:
    product: str
    source_sha256: str
    bjdref: float
    midpoint: float
    correction_days: float
    utc_jd: float
    seconds: float
    quality: int
    noise: float
    crval: tuple
    crpix: tuple
    cd: tuple
    shape: tuple
    pixels: bytes
    mask: bytes

    @property
    def metadata(self):
        record = asdict(self)
        for name in ("pixels", "mask"):
            record[name + "_sha256"] = sha256(record.pop(name)).hexdigest()
        return record


@dataclass(frozen=True)
class Inputs:
    query: Query
    response_sha256: str
    coverage_sha256: str
    solution: str
    observer_solution: str
    ccd: int
    # Tuples of (UTC JD, RA degrees, Dec degrees).
    track: tuple
    exposures: tuple

    @property
    def manifest(self):
        return dict(schema="invented-exposures.v1", query=asdict(self.query),
                    response_sha256=self.response_sha256, coverage_sha256=self.coverage_sha256,
                    solution=self.solution, observer_solution=self.observer_solution,
                    ccd=self.ccd, track_sha256=digest(self.track),
                    time_system="TDB", time_reference="SOLARSYSTEM", time_unit="d",
                    correction="subtract-before-UTC", wcs="TAN/CD", unit="adu", dtype="<f4",
                    products=[frame.metadata for frame in self.exposures])

    @property
    def sha256(self):
        return digest(self.manifest)


def verify_inputs(inputs, expected_sha256):
    if type(inputs) is not Inputs or inputs.sha256 != expected_sha256:
        raise ValueError("input manifest differs from frozen commitment")


def _number(header, key):
    v = header[key]
    if type(v) not in (int, float) or not math.isfinite(v):
        raise ValueError("non-finite FITS keyword " + key)
    return float(v)


def _decode(raw, query, ccd):
    from astropy.io import fits
    import numpy as np
    if type(raw) is not bytes or not raw.startswith(b"SIMPLE  =") or len(raw) % 2880:
        raise ValueError("expected generated FITS bytes")
    with fits.open(BytesIO(raw), memmap=False) as hdus:
        hdus.verify("exception")
        if len(hdus) != 2 or hdus[1].name != "MASK":
            raise ValueError("expected image and mask")
        header = hdus[0].header
        if any(len(h) != len(set(h.keys())) for h in (header, hdus[1].header)):
            raise ValueError("duplicate FITS keyword")
        fixed = dict(SECTOR=query.sector, CAMERA=query.camera, CCD=ccd, CALVER=query.calibration,
                     BUNIT="adu", TIMESYS="TDB", TIMEREF="SOLARSYSTEM", TIMEUNIT="d",
                     TIMEPIXR=0.5, BJDREFI=2457000, BJDREFF=0.0, CTYPE1="RA---TAN",
                     CTYPE2="DEC--TAN", CUNIT1="deg", CUNIT2="deg")
        if any(type(header[k]) is not type(v) or header[k] != v for k, v in fixed.items()):
            raise ValueError("unexpected FITS product, unit, time reference or WCS")
        pixels, mask = hdus[0].data, hdus[1].data
        if (pixels is None or mask is None or pixels.ndim != 2 or min(pixels.shape) < 11
                or mask.shape != pixels.shape or pixels.dtype != ">f4" or mask.dtype != "uint8"
                or not np.all(np.isfinite(pixels)) or mask.max() > 1):
            raise ValueError("invalid generated image or mask")
        product, quality = header["PRODUCT"], header["QUALITY"]
        start, stop, mid, cadence, correction, seconds, noise = (
            _number(header, k) for k in ("TSTART", "TSTOP", "TIME", "TIMEDEL",
                                         "TIMECORR", "EXPTIME", "READNOIS"))
        if (type(product) is not str or not product.startswith("fake-") or not product[5:]
                or type(quality) is not int or not 0 <= quality < 2**32
                or not 0 < seconds <= 86400 or not 1e-6 <= noise <= 1e6
                or abs(correction) > 0.01 or abs(mid-(start+stop)/2) > 1e-9
                or abs(stop-start-cadence) > 1e-9 or abs(cadence*86400-seconds) > 1e-5):
            raise ValueError("invalid product, quality, timing or noise")
        crval = tuple(_number(header, k) for k in ("CRVAL1", "CRVAL2"))
        crpix = tuple(_number(header, k) for k in ("CRPIX1", "CRPIX2"))
        cd = tuple(_number(header, k) for k in ("CD1_1", "CD1_2", "CD2_1", "CD2_2"))
        if (not 0 <= crval[0] < 360 or not -90 < crval[1] < 90
                or not all(1 <= p <= n for p, n in zip(crpix, pixels.shape[::-1]))
                or any(not 0.001 <= s <= 0.01 for s in np.linalg.svd(
                    np.asarray(cd).reshape(2, 2), compute_uv=False))
                or any(k.startswith(("PC1_", "PC2_", "CDELT", "CROTA", "PV1_", "PV2_"))
                       for k in header)):
            raise ValueError("invalid or ambiguous TAN projection")
        return dict(product=product, source_sha256=sha256(raw).hexdigest(),
                    bjdref=header["BJDREFI"]+header["BJDREFF"], midpoint=mid,
                    correction_days=correction, seconds=seconds, quality=quality,
                    noise=noise, crval=crval, crpix=crpix, cd=cd, shape=pixels.shape,
                    pixels=pixels.astype("<f4").tobytes(), mask=mask.tobytes())


def freeze_inputs(query, table, coverage, products):
    """Parse only generated data. Require a complete, uniquely identified delivery."""
    if (type(query) is not Query or type(products) is not tuple or len(products) != query.exposures
            or query.calibration != "FAKE-CAL-1"):
        raise ValueError("expected complete fixture and known calibration")
    packet = parse_horizons(table, query.start, step_minutes=query.step_minutes, count=query.count)
    if any(packet[key] != getattr(query, key) for key in ("target", "observer", "frame", "time_scale")):
        raise ValueError("query/response mismatch")
    detector = parse_coverage(coverage, query.sector)
    if int(detector["camera"]) != query.camera:
        raise ValueError("camera mismatch")
    ccd = int(detector["ccd"])
    with offline_coordinates():
        from astropy.io.fits.verify import VerifyError
        from astropy.time import Time
        from geometry import spacecraft_utc_jd
        try:
            decoded = [_decode(raw, query, ccd) for raw in products]
        except (OSError, TypeError, KeyError, VerifyError) as exc:
            raise ValueError("invalid FITS delivery") from exc
        times = spacecraft_utc_jd([f["midpoint"] for f in decoded],
                                  [f["correction_days"] for f in decoded], decoded[0]["bjdref"])
        samples = packet["samples"]
        grid = Time([_time(s["epoch"]) for s in samples], scale="utc").jd
    if (len({row["product"] for row in decoded}) != len(decoded)
            or any((b-a) * 86400 < (f["seconds"] + g["seconds"]) / 2 - 0.001
                   for a, b, f, g in zip(times, times[1:], decoded, decoded[1:]))):
        raise ValueError("duplicate product, unordered or overlapping exposure")
    if times[0] - 4 < grid[0] or times[-1] + 4 > grid[-1]:
        raise ValueError("ephemeris does not cover time controls")
    track = tuple((float(t), row["ra_deg"], row["dec_deg"]) for t, row in zip(grid, samples))
    exposures = tuple(Exposure(utc_jd=float(t), **row) for t, row in zip(times, decoded))
    return Inputs(query, digest(table), digest(coverage), packet["solution"],
                  packet["observer_solution"], ccd, track, exposures)
