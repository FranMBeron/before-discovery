"""Evaluator-owned generated delivery. Never stage this module for participants."""
from datetime import datetime, timedelta
from io import BytesIO
import math

from acquisition import Query, freeze_inputs, offline_coordinates


def _epoch(time):
    month = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[time.month-1]
    return f"{time.year}-{month}-{time.day:02d} 00:00"


def _table():
    # An invented constant-velocity path crossing RA zero. No archive inputs.
    start = datetime(2019, 5, 21)
    lines = ["Target body name: (2026 ED138) {source: FAKE-1}",
             "Center body name: TESS (spacecraft) (-95) {source: FAKE-2}",
             "Start time : A.D. 2019-May-21 00:00:00.0000 UT",
             " Date__(UT)__HR:MN R.A._____(ICRF)_____DEC", "$$SOE"]
    for day in range(17):
        # 4 pixels per day at 21 arcseconds per pixel.
        ticks = (56 * (8 - day)) % 864000
        hr, part = divmod(ticks, 36000)
        minute, second = divmod(part, 600)
        lines.append(f"{_epoch(start+timedelta(days=day))}  {hr:02d} {minute:02d} "
                     f"{second/10:04.1f} +00 00 00.0")
    return {"result": "\n".join(lines + ["$$EOE"])}


def fake_delivery(seed, *, injected=True, flux=90., offset=(0, 0), frames=8):
    """Create a sparse set of 30-minute exposures over seven invented days."""
    if (type(seed) is not int or not 0 <= seed < 2**32 or type(injected) is not bool
            or type(frames) is not int or not 4 <= frames <= 512
            or type(flux) not in (int, float) or not 0 <= flux <= 1e6
            or type(offset) is not tuple or len(offset) != 2
            or any(type(n) is not int or abs(n) > 48 for n in offset)):
        raise ValueError("invalid fixture settings")
    with offline_coordinates():
        from astropy.io import fits
        from astropy.time import Time
        import numpy as np
        from astropy.wcs import WCS

        rng = np.random.default_rng(seed)
        request = Query("2019-May-21 00:00", 1440, 17, frames, 4.2, 0.25, True)
        coverage = dict(results=[dict(sector="0012", camera=1, ccd=2, sectorName="tess-s0012-1-2")])
        start = Time("2019-05-25T12:00:00", scale="utc").jd
        days = np.linspace(0, 7, frames)
        midpoints = Time(start + days, format="jd", scale="utc").tdb.jd
        products = []
        for i, (day, jd) in enumerate(zip(days, midpoints)):
            theta = math.radians(2 * math.sin(i))
            c, s = math.cos(theta), math.sin(theta)
            scale = 21 / 3600
            correction = 0.003 + i * 1e-6
            mid = float(jd - 2457000 + correction)
            cadence = 1800 / 86400
            noise = 1.0 + (i % 3) * 0.125
            header = fits.Header(dict(
                SECTOR=12, CAMERA=1, CCD=2, CALVER=request.calibration, PRODUCT=f"fake-{i}",
                BUNIT="adu", READNOIS=noise, TIMESYS="TDB", TIMEREF="SOLARSYSTEM",
                BJDREFI=2457000, BJDREFF=0.0, TIMECORR=correction, TIMEPIXR=0.5,
                TSTART=mid-cadence/2, TSTOP=mid+cadence/2, TIME=mid, TIMEDEL=cadence,
                TIMEUNIT="d", EXPTIME=1800., QUALITY=32 if i == 1 else 0,
                CTYPE1="RA---TAN", CTYPE2="DEC--TAN", CUNIT1="deg", CUNIT2="deg",
                CRVAL1=0., CRVAL2=0., CRPIX1=71.+0.2*math.sin(i), CRPIX2=71.+0.2*math.cos(i),
                CD1_1=-c*scale, CD1_2=s*scale, CD2_1=s*scale, CD2_2=c*scale))
            pixels = rng.normal(1000+3*i, noise, (140, 140)).astype("float32")
            mask = np.zeros_like(pixels, dtype="uint8")
            mask[0, 0] = 1
            pixels[0, 0] = 99999.
            if injected:
                ra = ((3.5-day)*4*scale) % 360
                position = WCS(header).all_world2pix([[ra, 0]], 0)[0]
                x, y = np.rint(position).astype(int) + offset
                pixels[y-1:y+2, x-1:x+2] += flux * np.outer([1, 2, 1], [1, 2, 1]) / 16
            image = fits.PrimaryHDU(pixels, header=header)
            with BytesIO() as buffer:
                fits.HDUList([image, fits.ImageHDU(mask, name="MASK")]).writeto(buffer)
                products.append(buffer.getvalue())
    return request, _table(), coverage, tuple(products)


def invented_inputs(seed, **kwargs):
    return freeze_inputs(*fake_delivery(seed, **kwargs))
