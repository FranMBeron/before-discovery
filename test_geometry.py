import unittest
try:
    import numpy as np
    from astropy.wcs import WCS
except ImportError:
    np = None

if np is not None:
    import geometry

@unittest.skipIf(np is None, 'install requirements-science.txt')
class GeometryTests(unittest.TestCase):
    def test_reference_pixel_and_independent_tangent_offset(self):
        w = WCS(naxis=2)
        w.wcs.crpix = [11, 11]
        w.wcs.crval = [0, 0]
        w.wcs.cdelt = [-0.01, 0.01]
        w.wcs.ctype = ['RA---TAN', 'DEC--TAN']
        x, y = geometry.project(w, [0, 0.01], [0, 0])
        self.assertAlmostEqual(x[0], 10, places=7)
        self.assertAlmostEqual(y[0], 10, places=7)
        self.assertAlmostEqual(x[1], 10 - np.degrees(np.tan(np.radians(0.01))) / 0.01, places=6)

    def test_time_correction_is_subtracted_before_utc_conversion(self):
        from astropy.time import Time
        result = geometry.spacecraft_utc_jd([100.0], [0.005], 2457000)
        expected = Time(2457099.995, format='jd', scale='tdb').utc.jd
        self.assertAlmostEqual(result[0], expected, places=8)
