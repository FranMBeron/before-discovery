"""Shared stateless B/C stack over frozen, generated FITS cutouts.

Offsets are in detector pixels after rounding. Interpolate RA on the
unwrapped track. A reversal reflects spacecraft times about the endpoints.
half=0 uses all exposures. half=1/2 select chronological halves before flags.
Each call reads bounded 9x9 windows, with no full-frame resampling.
"""
import math

from acquisition import verify_inputs
from ledger import file_digest
from tool_registry import IntegerArgument, Operation, ToolRegistry


def _positions(inputs, reverse, day_shift):
    """Vectorized linear ephemeris interpolation and per-frame TAN/CD inverse."""
    import numpy as np
    frames = inputs.exposures
    grid, ra, dec = np.asarray(inputs.track).T
    times = np.array([e.utc_jd for e in frames])
    when = (times[0]+times[-1]-times if reverse else times) + day_shift
    if when.min() < grid[0] or when.max() > grid[-1]:
        raise ValueError("ephemeris does not span requested times")
    lon = np.interp(when, grid, np.unwrap(np.radians(ra)))
    lat = np.interp(when, grid, np.radians(dec))
    ra0, dec0 = np.radians([e.crval for e in frames]).T
    tangent = np.cos(lat) * np.cos(lon-ra0)
    z = np.sin(dec0)*np.sin(lat) + np.cos(dec0)*tangent
    if np.any(z <= 1e-12):
        raise ValueError("outside tangent hemisphere")
    east = np.cos(lat) * np.sin(lon-ra0)
    north = np.cos(dec0) * np.sin(lat) - np.sin(dec0) * tangent
    cd = np.array([e.cd for e in frames]).reshape(-1, 2, 2)
    uv = np.degrees(np.array([east, north]) / z).T
    # Explicit singleton RHS works with both NumPy 1 and 2.
    delta = np.linalg.solve(cd, uv[..., None])[..., 0]
    return delta + np.array([e.crpix for e in frames]) - 1


def _sample(frame, position, dx, dy, annulus):
    import numpy as np
    x, y = (round(float(p))+offset for p, offset in zip(position, (dx, dy)))
    row = dict(product=frame.product, x=x, y=y, flux=None, background=None,
               weight=None, excluded=None)
    h, w = frame.shape
    if frame.quality:
        row["excluded"] = "quality"
    elif not (4 <= x < w-4 and 4 <= y < h-4):
        row["excluded"] = "edge"
    else:
        window = np.s_[y-4:y+5, x-4:x+5]
        mask = np.frombuffer(frame.mask, "u1").reshape(frame.shape)[window]
        sky = annulus & (mask == 0)
        n = int(sky.sum())
        if mask[3:6, 3:6].any():
            row["excluded"] = "masked_aperture"
        elif n < 28:
            row["excluded"] = "insufficient_background"
        else:
            pixels = np.frombuffer(frame.pixels, "<f4").reshape(frame.shape)[window].astype(float)
            level = float(pixels[sky].mean())
            patch = pixels[3:6, 3:6] - level
            # Shared local sky estimate adds the covariance term 9^2/n.
            weight = 1. / (frame.noise**2 * (9 + 81/n))
            row.update(flux=float(patch.sum()), weight=weight, background=level)
            return row, patch
    return row, None


def mission_tools(inputs, expected_sha256):
    """Bind the same versioned operation and validated input to either B or C."""
    import numpy as np
    verify_inputs(inputs, expected_sha256)
    annulus = np.ones((9, 9), dtype=bool)
    annulus[2:7, 2:7] = False
    annulus.flags.writeable = False

    def stack(dx, dy, day_shift, reverse, half):
        positions = _positions(inputs, reverse, day_shift)
        n = len(positions)
        bounds = (slice(None), slice(0, n//2), slice(n//2, n))[half]
        result = dict(unit="adu", frames=[], stack=None, flux=None, uncertainty=None, centroid=None)
        accumulated = np.zeros((3, 3))
        total = 0.
        for frame, p in zip(inputs.exposures[bounds], positions[bounds]):
            row, patch = _sample(frame, p, dx, dy, annulus)
            result["frames"].append(row)
            if patch is not None:
                total += row["weight"]
                accumulated += patch * row["weight"]
        if total:
            image = accumulated / total
            signal = float(image.sum())
            result.update(stack=image.tolist(), flux=signal, uncertainty=1/math.sqrt(total))
            if signal > 0:
                result["centroid"] = [float((v[2]-v[0])/signal)
                                      for v in (image.sum(axis=0), image.sum(axis=1))]
        return result

    schema = (IntegerArgument("dx", -48, 48), IntegerArgument("dy", -48, 48),
              IntegerArgument("day_shift", -4, 4), IntegerArgument("reverse", 0, 1),
              IntegerArgument("half", 0, 2))
    return ToolRegistry(expected_sha256, [Operation("mission_stack.v1", schema, stack)],
                        implementation_sha256=file_digest(__file__))
