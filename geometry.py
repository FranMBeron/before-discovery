"""Explicit spacecraft-time conversion and celestial WCS projection."""
import numpy as np
from astropy.time import Time


def spacecraft_utc_jd(btjd, timecorr, bjdref):
    btjd = np.asarray(btjd, dtype=float)
    timecorr = np.asarray(timecorr, dtype=float)
    if btjd.shape != timecorr.shape or not np.all(np.isfinite(btjd)) or not np.all(np.isfinite(timecorr)):
        raise ValueError('finite time and correction required for every exposure')
    return Time(bjdref + btjd - timecorr, format='jd', scale='tdb').utc.jd


def project(wcs, ra, dec):
    x, y = wcs.world_to_pixel_values(ra, dec)
    if not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
        raise ValueError('invalid WCS projection')
    return x, y
