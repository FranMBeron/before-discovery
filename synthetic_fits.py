"""Optional FITS adapter for invented images only. No input path or URL API."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from ledger import digest
from synthetic_sky import _project, _validate


def roundtrip(raw):
    """Return a scene rebuilt from local FITS planes and Astropy pixel positions.

    The ephemeris and original WCS parameters remain supplied metadata. FITS
    stores each image, its time, quality mask, integer flags and a TAN header.
    Opening only our own temporary files keeps this path offline and synthetic.
    """
    _validate(raw)
    # Apply the same tangent-hemisphere cutoff as project.v1. The pixel
    # positions returned below are still computed independently by Astropy.
    center = len(raw["frames"][0]["pixels"]) // 2
    for point in raw["ephemeris"]:
        _project(raw["wcs"], point, center)
    from astropy.utils import data

    with data.conf.set_temp("allow_internet", False):
        from astropy.utils import iers

        with iers.conf.set_temp("auto_download", False), TemporaryDirectory() as tmp:
            return _transfer(raw, Path(tmp))


def _transfer(raw, folder):
    from astropy.io import fits
    from astropy.wcs import WCS
    import numpy as np

    wcs = raw["wcs"]
    scale = wcs["scale_arcsec"] / 3600
    center = len(raw["frames"][0]["pixels"]) // 2 + 1  # FITS is one-based.
    header = fits.Header({
        "CTYPE1": "RA---TAN", "CTYPE2": "DEC--TAN",
        "CRPIX1": center, "CRPIX2": center,
        "CRVAL1": wcs["ra_deg"], "CRVAL2": wcs["dec_deg"],
        "CDELT1": -scale, "CDELT2": scale, "BUNIT": "adu",
    })
    rebuilt = deepcopy(dict(raw, frames=[]))
    positions = []
    for i, (frame, point) in enumerate(zip(raw["frames"], raw["ephemeris"])):
        path = folder / f"synthetic-{i}.fits"
        image = fits.PrimaryHDU(np.asarray(frame["pixels"], dtype="float64"), header=header)
        image.header["TIMESEC"] = frame["time_s"]
        mask = fits.ImageHDU(np.asarray(frame["mask"], dtype="uint8"), name="MASK")
        # FITS planes have a single dtype. All accepted integers fit exactly
        # in float64, but JSON hashes distinguish e.g. 11 from 11.0.
        flags = [[type(v) is int for v in row] for row in frame["pixels"]]
        integers = fits.ImageHDU(np.asarray(flags, dtype="uint8"), name="ISINT")
        fits.HDUList([image, mask, integers]).writeto(path)
        with fits.open(path, memmap=False) as hdus:
            pixels = hdus[0].data.tolist()
            for y, x in zip(*np.nonzero(hdus["ISINT"].data)):
                pixels[y][x] = int(pixels[y][x])
            rebuilt["frames"].append({
                "time_s": hdus[0].header["TIMESEC"],
                "pixels": pixels,
                "mask": hdus["MASK"].data.astype(bool).tolist(),
            })
            model = WCS(hdus[0].header)
            xy = model.all_world2pix([[point["ra_deg"], point["dec_deg"]]], 0)
            if not np.isfinite(xy).all():
                raise ValueError("non-finite FITS projection")
            positions.append(xy[0].tolist())
    _validate(rebuilt)
    if digest(rebuilt) != digest(raw):
        raise ValueError("FITS transfer changed the synthetic input")
    return rebuilt, positions
