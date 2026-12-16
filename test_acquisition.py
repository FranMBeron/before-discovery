"""Optional generated FITS exposure and manifest tests. No archive traffic."""
from dataclasses import FrozenInstanceError, replace
from importlib.util import find_spec
from io import BytesIO
import unittest


@unittest.skipUnless(find_spec("astropy"), "optional Astropy unavailable")
class AcquisitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from acquisition import freeze_inputs
        from mission_fixture import fake_delivery
        cls.request, cls.table, cls.coverage, cls.products = fake_delivery(101)
        cls.inputs = freeze_inputs(cls.request, cls.table, cls.coverage, cls.products)

    def mutate(self, key, value):
        from astropy.io import fits
        from acquisition import offline_coordinates
        with offline_coordinates(), fits.open(BytesIO(self.products[0])) as hdus:
            hdus[0].header[key] = value
            out = BytesIO()
            hdus.writeto(out)
            return (out.getvalue(), *self.products[1:])

    def test_immutable_manifest_commits_product_identity_pixels_and_metadata(self):
        from acquisition import verify_inputs
        from ledger import digest
        x = self.inputs
        self.assertEqual(digest(x.manifest), x.sha256)
        self.assertEqual(len(x.exposures), 8)
        self.assertEqual(x.manifest["query"]["observer"], "TESS (-95)")
        self.assertEqual(x.manifest["solution"], "FAKE-1")
        self.assertEqual(len({e.product for e in x.exposures}), 8)
        with self.assertRaises(FrozenInstanceError):
            x.exposures[0].quality = 5
        with self.assertRaises(TypeError):
            x.exposures[0].pixels[0] = 1
        detached = x.manifest
        detached["query"]["observer"] = "Earth"
        self.assertEqual(x.manifest["query"]["observer"], "TESS (-95)")
        verify_inputs(x, x.sha256)
        first = x.exposures[0]
        for patch in (dict(quality=5), dict(product="fake-id"), dict(pixels=first.pixels[::-1]),
                      dict(utc_jd=first.utc_jd + 1), dict(mask=first.mask[::-1])):
            changed = replace(x, exposures=(replace(first, **patch), *x.exposures[1:]))
            with self.assertRaises(ValueError):
                verify_inputs(changed, x.sha256)
        with self.assertRaises(ValueError):
            verify_inputs(x, digest("foreign"))

    def test_exact_spacecraft_midpoints_wcs_and_quality_survive_fits(self):
        from acquisition import offline_coordinates
        with offline_coordinates():
            from astropy.time import Time
            from astropy.wcs import WCS
            from astropy.io import fits
            for i, (frame, raw) in enumerate(zip(self.inputs.exposures, self.products)):
                self.assertAlmostEqual(frame.utc_jd, Time("2019-05-25T12:00:00", scale="utc").jd+i,
                                       places=7)
                self.assertNotEqual(frame.correction_days, 0)
                self.assertAlmostEqual(frame.seconds, 1800)
                with fits.open(BytesIO(raw)) as hdus:
                    header = hdus[0].header
                    self.assertEqual(frame.quality, header["QUALITY"])
                    self.assertEqual(tuple(WCS(header).wcs.crpix), frame.crpix)
                    self.assertEqual(tuple(WCS(header).wcs.cd.ravel()), frame.cd)
        self.assertTrue(any(e.quality != 0 for e in self.inputs.exposures))

    def test_pinning_invalid_normalized_data_cannot_bypass_schema_checks(self):
        from acquisition import verify_inputs
        x = self.inputs
        first, *rest = x.exposures
        for patch in (dict(quality=False), dict(product=""), dict(noise=0.),
                      dict(pixels=first.pixels[:-4]), dict(mask=b"\x02"*len(first.mask)),
                      dict(cd=(0.,)*4), dict(shape=(1, 1)), dict(utc_jd=first.utc_jd+0.01)):
            changed = replace(x, exposures=(replace(first, **patch), *rest))
            with self.subTest(key=list(patch)), self.assertRaises(ValueError):
                verify_inputs(changed, changed.sha256)
        for track in ((), x.track[::-1], (x.track[0], *x.track[:-1])):
            changed = replace(x, track=track)
            with self.assertRaises(ValueError):
                verify_inputs(changed, changed.sha256)

    def test_reject_drift_duplicate_missing_and_invalid_header_contract(self):
        from acquisition import freeze_inputs
        for field, value in (("SECTOR", 13), ("CAMERA", 2), ("CCD", 1), ("CALVER", "other"),
                             ("BUNIT", "Jy"), ("QUALITY", -1), ("QUALITY", True),
                             ("TIMESYS", "UTC"), ("TIMEREF", "LOCAL"), ("TIMEPIXR", 0),
                             ("TIMEUNIT", "s"), ("TSTART", 0.), ("TIME", 0.), ("TIMEDEL", 1.0),
                             ("TIMECORR", 99.), ("BJDREFI", 0), ("CTYPE1", "RA---SIN"),
                             ("CRVAL2", 99.), ("CRPIX1", 0.), ("READNOIS", 0.)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                freeze_inputs(self.request, self.table, self.coverage, self.mutate(field, value))
        for products in ((), self.products[::-1], self.products[1:],
                         (self.products[0], *self.products[:-1]), ("invented.fits",), (b"bad",)):
            with self.assertRaises(ValueError):
                freeze_inputs(self.request, self.table, self.coverage, products)

    def test_query_response_and_control_padding_are_mandatory(self):
        from acquisition import freeze_inputs
        for patch in (dict(observer="Earth"), dict(target="other"), dict(time_scale="TDB"),
                      dict(frame="ICRS"), dict(later_observations=None), dict(orbit_sigma_arcsec=-1),
                      dict(step_minutes=12), dict(count=2), dict(calibration="other")):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                query = replace(self.request, **patch)
                freeze_inputs(query, self.table, self.coverage, self.products)
        # A valid but short grid cannot cover the +4 day control.
        lines = self.table["result"].splitlines()
        table = {"result": "\n".join(lines[:-2] + lines[-1:])}
        with self.assertRaisesRegex(ValueError, "control"):
            freeze_inputs(replace(self.request, count=self.request.count-1),
                          table, self.coverage, self.products)
