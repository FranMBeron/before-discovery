"""Optional local FITS and coordinate checks with both download paths disabled."""
from importlib.util import find_spec
import unittest
from unittest.mock import patch

import synthetic_fits
from synthetic_fits import roundtrip
from synthetic_sky import make_scene, sky_tools


@unittest.skipUnless(find_spec("astropy"), "optional Astropy unavailable")
class SyntheticFitsTests(unittest.TestCase):
    def test_internet_and_iers_off_for_full_transfer_and_cleanup_on_failure(self):
        with patch.object(synthetic_fits, "_transfer") as transfer:
            def check_flags(raw, folder):
                from astropy.utils import data, iers
                self.assertFalse(data.conf.allow_internet)
                self.assertFalse(iers.conf.auto_download)
                self.assertTrue(folder.is_dir())
                raise OSError("invented FITS write failure")

            transfer.side_effect = check_flags
            with self.assertRaisesRegex(OSError, "invented FITS write failure"):
                roundtrip(make_scene(2))
            self.assertFalse(transfer.call_args.args[1].exists())

    def test_roundtrip_preserves_arrays_metadata_and_stack(self):
        for size, injected in ((25, True), (34, False)):
            with self.subTest(size=size, injected=injected):
                raw = make_scene(73, size=size, injected=injected, dx=-3, dy=2)
                restored, positions = roundtrip(raw)
                self.assertEqual(raw, restored)
                tools = sky_tools(restored)
                direct = sky_tools(raw)
                self.assertEqual(tools.input_sha256, direct.input_sha256)
                args = dict(input_sha256=tools.input_sha256, dx=-3, dy=2)
                self.assertEqual(tools.execute("stack.v1", args), direct.execute("stack.v1", args))
                self.assertEqual(len(positions), len(raw["frames"]))
                for i, (x, y) in enumerate(positions):
                    p = tools.execute("project.v1", dict(input_sha256=tools.input_sha256, frame=i))
                    self.assertAlmostEqual(p["x"], x)
                    self.assertAlmostEqual(p["y"], y)

    def test_independent_tan_projection_at_high_declination(self):
        raw = make_scene(9, frames=3)
        raw["wcs"].update(ra_deg=0.001, dec_deg=82.7)
        for i, point in enumerate(raw["ephemeris"]):
            point.update(ra_deg=(359.99 + 0.03*i) % 360, dec_deg=82.701 - 0.002*i)
        restored, positions = roundtrip(raw)
        tools = sky_tools(restored)
        for i, (x, y) in enumerate(positions):
            p = tools.execute("project.v1", dict(input_sha256=tools.input_sha256, frame=i))
            self.assertAlmostEqual(p["x"], x)
            self.assertAlmostEqual(p["y"], y)

    def test_reject_untrusted_filenames_and_non_scenes(self):
        for raw in ("path.fits", b"data", {"frames": []}):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                roundtrip(raw)

    def test_reject_tangent_horizon_and_far_hemisphere(self):
        for ra in (89.99999999999, 180.0):
            raw = make_scene(2, frames=2)
            raw["wcs"].update(ra_deg=0.0, dec_deg=0.0)
            raw["ephemeris"][0].update(ra_deg=ra, dec_deg=0.0)
            with self.subTest(ra=ra), self.assertRaises(ValueError):
                roundtrip(raw)

    def test_reject_nonfinite_wcs_output_for_valid_direction(self):
        from astropy.utils import data
        with data.conf.set_temp("allow_internet", False):
            from astropy.utils import iers
            with iers.conf.set_temp("auto_download", False):
                import numpy as np
                with patch("astropy.wcs.WCS.all_world2pix",
                           return_value=np.array([[1.0, float("nan")]])):
                    with self.assertRaises(ValueError):
                        roundtrip(make_scene(2, frames=2))
