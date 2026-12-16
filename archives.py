"""Read-only parsers for a narrow Horizons UT/ICRF table and TESScut coverage.

No acquisition client. The table contract is minute resolution and sexagesimal
coordinates. Unsupported formats fail closed instead of guessing conversions.
"""
from copy import deepcopy
from datetime import datetime
import re


_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
_EPOCH = r"[0-9]{4}-[A-Z][a-z]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}"
_FIELDS = re.compile(
    rf"({_EPOCH}) +([0-9]{{2}}) +([0-9]{{2}}) +([0-9]{{2}}(?:\.[0-9]{{1,9}})?)"
    r" +([+-])([0-9]{2}) +([0-9]{2}) +([0-9]{2}(?:\.[0-9]{1,9})?)"
)
_SOURCE = r"\{source: *([a-zA-Z0-9#._/-]+)\}"


def _time(epoch):
    if type(epoch) is not str or not re.fullmatch(_EPOCH, epoch):
        raise ValueError("expected a minute-resolution epoch")
    return datetime(int(epoch[:4]), _MONTHS.index(epoch[5:8]) + 1, int(epoch[9:11]),
                    int(epoch[12:14]), int(epoch[15:17]))


def _sample(row):
    match = _FIELDS.fullmatch(row)
    if not match:
        raise ValueError("unexpected ephemeris columns")
    epoch, h, m, s, sign, d, dm, ds = match.groups()
    h, m, s, d, dm, ds = int(h), int(m), float(s), int(d), int(dm), float(ds)
    if (h >= 24 or m >= 60 or s >= 60 or d > 90 or dm >= 60 or ds >= 60
            or d == 90 and (dm or ds)):
        raise ValueError("coordinate outside sexagesimal range")
    return dict(epoch=epoch, ra_deg=15 * (h + m / 60 + s / 3600),
                dec_deg=(-1 if sign == "-" else 1) * (d + dm / 60 + ds / 3600))


def _header(line, pattern):
    result = re.fullmatch(pattern, line)
    if not result:
        raise ValueError("unexpected ephemeris header")
    return result


def parse_horizons(payload, expected_epoch, *, step_minutes=None, count=None):
    if (type(payload) is not dict or type(payload.get("result")) is not str or "error" in payload
            or any(n is not None and (type(n) is not int or n <= 0) for n in (step_minutes, count))):
        raise ValueError("invalid ephemeris envelope or requested grid")
    start = _time(expected_epoch)
    text = payload["result"]
    if text.count("$$SOE") != 1 or text.count("$$EOE") != 1:
        raise ValueError("ambiguous ephemeris")
    lines = [line.strip() for line in text.strip().splitlines()]
    first, last = lines.index("$$SOE"), lines.index("$$EOE")
    if last != len(lines) - 1 or last <= first + 1:
        raise ValueError("unexpected ephemeris boundaries")
    # Closed four-line fixture format. Counting only matching declarations
    # would silently accept a second body, center site or time system.
    if first != 4:
        raise ValueError("missing, extra or ambiguous ephemeris headers")
    target = _header(lines[0], r"Target body name: *\(2026 ED138\) *" + _SOURCE)
    observer = _header(lines[1], r"Center body name: *TESS \(spacecraft\) \(-95\) *" + _SOURCE)
    _header(lines[2], rf"Start time *: *A\.D\. {re.escape(expected_epoch)}:00(?:\.0+)? UT")
    _header(lines[3], r"Date__\(UT\)__HR:MN +R\.A\._____\(ICRF\)_____DEC")
    rows = lines[first+1:last]
    samples = [_sample(row) for row in rows]
    times = [_time(sample["epoch"]) for sample in samples]
    if times[0] != start or (count is not None and len(rows) != count):
        raise ValueError("unexpected epoch or length")
    steps = {(b - a).total_seconds() / 60 for a, b in zip(times, times[1:])}
    if steps and (len(steps) != 1 or min(steps) <= 0 or step_minutes is not None and step_minutes not in steps):
        raise ValueError("expected an increasing uniform grid")
    return dict(target="2026 ED138", solution=target.group(1), observer="TESS (-95)",
                observer_solution=observer.group(1), frame="ICRF", time_scale="UT",
                rows=rows, samples=samples)


def parse_coverage(payload, sector):
    if (type(payload) is not dict or type(payload.get("results")) is not list or "error" in payload
            or type(sector) is not int or not 1 <= sector <= 9999):
        raise ValueError("invalid coverage response or sector")
    matches = []
    for row in payload["results"]:
        if (type(row) is not dict or type(row.get("sector")) not in (str, int)
                or not re.fullmatch("[0-9]{1,4}", str(row["sector"])) or not int(row["sector"])):
            raise ValueError("invalid sector identity")
        if int(row["sector"]) == sector:
            matches.append(row)
    if len(matches) != 1:
        raise ValueError("missing or ambiguous sector coverage")
    row = matches[0]
    if any(type(row.get(k)) not in (str, int) or str(row[k]) not in ("1", "2", "3", "4")
           for k in ("camera", "ccd")):
        raise ValueError("invalid detector")
    expected = "tess-s%04d-%s-%s" % (sector, row["camera"], row["ccd"])
    if row.get("sectorName") != expected:
        raise ValueError("inconsistent detector identity")
    return deepcopy(row)
