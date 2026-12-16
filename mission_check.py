"""Independent synthetic challenge. This code and the truth stay external.

No participant, C runtime, planner, or fixture generator imports. The submitted
packet contains the nominal coadd, two chronological halves and three wrong-time
coadds. The scorer rebuilds those using independent scalar interpolation and
Astropy WCS, then applies the same reference procedure to hidden controls.
These are engineering thresholds for generated pixels only.
"""
from bisect import bisect_right
from math import fsum, hypot, isclose, isfinite, sqrt
from statistics import median, stdev
from struct import unpack_from

from acquisition import offline_coordinates, verify_inputs


def _offsets():
    """Seven rings of twelve integer offsets within the closed 8..48 range."""
    for radius, diagonal in ((8, 7), (14, 12), (20, 17), (26, 23), (32, 28), (40, 35), (48, 41)):
        for a, b in ((radius, 0), (diagonal, radius//2), (radius//2, diagonal)):
            yield from ((a, b), (-b, a), (-a, -b), (b, -a))


def _coordinates(points, jd):
    i = min(len(points)-2, bisect_right(points, (jd, float("inf"))) - 1)
    if i < 0 or jd > points[-1][0]:
        raise ValueError("reference time outside supplied track")
    (a, x0, y0), (b, x1, y1) = points[i:i+2]
    f = (jd-a)/(b-a)
    # Interpolate on the shorter RA arc including the zero crossing.
    return [(x0+f*((x1-x0+180) % 360-180)) % 360, y0+f*(y1-y0)]


def _trajectories(inputs):
    frames = inputs.exposures
    total = frames[0].utc_jd + frames[-1].utc_jd
    paths = {"nominal": [], "reverse": [], "minus4": [], "plus4": []}
    with offline_coordinates():
        from astropy.wcs import WCS
        for e in frames:
            w = WCS(naxis=2)
            w.wcs.ctype = ["RA---TAN", "DEC--TAN"]
            w.wcs.crval = e.crval
            w.wcs.crpix = e.crpix
            w.wcs.cd = [e.cd[:2], e.cd[2:]]
            t = e.utc_jd
            points = [_coordinates(inputs.track, jd) for jd in (t, total-t, t-4, t+4)]
            for key, point in zip(paths, w.all_world2pix(points, 0)):
                if not all(map(isfinite, point)):
                    raise ValueError("invalid reference projection")
                paths[key].append(tuple(round(float(v)) for v in point))
    return paths


def _pixel(frame, x, y, dx, dy, injection):
    idx = (y+dy)*frame.shape[1] + x+dx
    if frame.mask[idx]:
        return None
    value = unpack_from("<f", frame.pixels, 4*idx)[0]
    if injection:
        # A weak outer halo changes the background estimate. Injecting a
        # scalar into a finished stack cannot reproduce this calibration.
        radius = max(abs(dx), abs(dy))
        if radius <= 1:
            value += 0.96 * injection * (2-abs(dx)) * (2-abs(dy)) / 16
        elif radius > 2:
            value += 0.04 * injection / 56
    return value


def _reference(frames, path, offset=(0, 0), injection=0.):
    rows, patches = [], []
    for frame, (u, v) in zip(frames, path):
        x, y = u+offset[0], v+offset[1]
        row = dict(product=frame.product, x=x, y=y, flux=None, weight=None,
                   background=None, excluded=None)
        rows.append(row)
        h, w = frame.shape
        if frame.quality:
            row["excluded"] = "quality"
            continue
        if min(x, y, w-1-x, h-1-y) < 4:
            row["excluded"] = "edge"
            continue
        sky, aperture = [], []
        for j in range(-4, 5):
            for i in range(-4, 5):
                value = _pixel(frame, x, y, i, j, injection)
                if value is not None:
                    if max(abs(i), abs(j)) < 2:
                        aperture.append(value)
                    elif max(abs(i), abs(j)) > 2:
                        sky.append(value)
        if len(aperture) != 9:
            row["excluded"] = "masked_aperture"
        elif len(sky) < 28:
            row["excluded"] = "insufficient_background"
        else:
            level = fsum(sky)/len(sky)
            variance = 9*frame.noise**2 + (9*frame.noise)**2/len(sky)
            residuals = [v-level for v in aperture]
            row.update(flux=fsum(residuals), weight=1/variance, background=level)
            patches.append([v/variance for v in residuals])
    reference = dict(unit="adu", frames=rows, flux=None, uncertainty=None, centroid=None, stack=None)
    if patches:
        weight = fsum(r["weight"] for r in rows if r["excluded"] is None)
        values = [fsum(column)/weight for column in zip(*patches)]
        flux = fsum(values)
        reference.update(flux=flux, uncertainty=sqrt(1/weight),
                         stack=[values[i:i+3] for i in (0, 3, 6)])
        if flux > 0:
            reference["centroid"] = [fsum(v*(i//k % 3-1) for i, v in enumerate(values))/flux
                                     for k in (1, 3)]
    return reference


def _consistent(expected, actual):
    if type(expected) is not type(actual):
        return False
    if type(expected) is float:
        return isfinite(actual) and isclose(expected, actual, rel_tol=1e-9, abs_tol=1e-7)
    if type(expected) is list:
        return len(actual) == len(expected) and all(_consistent(a, b) for a, b in zip(expected, actual))
    if type(expected) is dict:
        return actual.keys() == expected.keys() and all(_consistent(v, actual[k]) for k, v in expected.items())
    return expected == actual


def _summary(result):
    rows = result["frames"]
    excluded = {r["product"]: r["excluded"] for r in rows if r["excluded"] is not None}
    used = len(rows)-len(excluded)
    # At least half the available exposures and never a single sample.
    complete = used >= 2 and 2*used >= len(rows)
    return dict(flux=result["flux"], uncertainty=result["uncertainty"], used=used,
                complete=complete, exclusions=excluded)


def _calibration(frames, path):
    for dx in (-31, -17, 0, 17, 31):
        for dy in (-26, -13, 13, 26):
            base = _reference(frames, path, (dx, dy))
            planted = _reference(frames, path, (dx, dy), injection=100.)
            row = dict(offset=[dx, dy], injected_flux=100., recovery=None,
                       background_delta=None, **_summary(planted))
            if row["complete"]:
                delta = [a["background"]-b["background"]
                         for a, b in zip(planted["frames"], base["frames"]) if not a["excluded"]]
                row.update(background_delta=median(delta),
                           recovery=(planted["flux"]-base["flux"])/row["injected_flux"])
            yield row


def evaluate(inputs, expected_sha256, submission, *, injected):
    """Challenge one blinded packet. Eligibility and cost accounting are external.

    Missing and failed controls remain in the result. Require 75% offset
    coverage, all wrong-time checks and all twenty calibrations. Only claimed
    detections require positive halves and centroid agreement.
    """
    verify_inputs(inputs, expected_sha256)
    if type(injected) is not bool:
        raise ValueError("expected a separate binary label")
    frames = inputs.exposures
    paths = _trajectories(inputs)
    path = paths.pop("nominal")
    cut = len(frames)//2
    packet = dict(nominal=_reference(frames, path),
                  halves=[_reference(frames[s], path[s]) for s in (slice(None, cut), slice(cut, None))],
                  wrong_time={name: _reference(frames, points) for name, points in paths.items()})
    replay = None if submission is None else _consistent(packet, submission)
    nominal = _summary(packet["nominal"])
    halves = [_summary(r) for r in packet["halves"]]
    wrong = {name: _summary(r) for name, r in packet["wrong_time"].items()}
    offsets = [dict(offset=list(d), **_summary(_reference(frames, path, d))) for d in _offsets()]
    usable = [r["flux"] for r in offsets if r["complete"]]
    scatter = stdev(usable) if len(usable) >= 63 else None
    for row in [nominal, *wrong.values()]:
        row["score"] = (row["flux"]-median(usable))/scatter if scatter and row["complete"] else None

    injections = list(_calibration(frames, path))
    recoveries = [r["recovery"] for r in injections if r["complete"]]
    recovery = median(recoveries) if len(recoveries) == 20 else None
    # Area-equivalent scale from the absolute determinant of the CD matrix.
    scale = median(3600*sqrt(abs(a*d-b*c)) for a, b, c, d in (e.cd for e in frames))
    tolerance = hypot(inputs.query.registration_sigma_px, inputs.query.orbit_sigma_arcsec/scale)
    centroid = packet["nominal"]["centroid"]
    error = hypot(*centroid) if centroid is not None else None
    claim = nominal["score"] >= 5 if nominal["score"] is not None else None
    classification = None if claim is None else ("T" if claim == injected else "F") + ("P" if claim else "N")
    alarms = sum(row["score"] is not None and abs(row["score"]) >= 3 for row in wrong.values())
    checks = dict(replay=replay is True, nominal_coverage=nominal["complete"],
                  offset_coverage=bool(scatter), wrong_time_coverage=all(r["complete"] for r in wrong.values()),
                  wrong_time=not alarms, recovery=recovery is not None and 0.8 <= recovery <= 1.2,
                  halves=all(r["complete"] and (not claim or r["flux"] > 0) for r in halves),
                  centroid=not claim or (error is not None and error <= tolerance),
                  label=claim == injected)
    failures = [name for name, passed in checks.items() if not passed]
    return dict(passed=not failures, replay_success=replay, failures=failures,
                reference_classification=classification,
                classification=classification if replay else None,
                validated_detections=int(not failures and injected),
                false_positives=int(classification == "FP")+alarms if replay and claim is not None else None,
                control_false_positives=alarms if replay and checks["wrong_time_coverage"] and scatter else None,
                nominal=nominal, halves=halves, wrong_time=wrong, offsets=offsets,
                usable_offsets=len(usable), scatter=scatter, injections=injections,
                median_recovery=recovery, centroid_error=error, centroid_limit=tolerance)
