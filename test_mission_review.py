"""Independent offline challenges to manifest custody and generated FITS semantics."""
from dataclasses import replace
from importlib.util import find_spec
from io import BytesIO
import unittest

from acquisition import freeze_inputs, offline_coordinates, verify_inputs
from mission_fixture import fake_delivery
from mission_tools import mission_tools


@unittest.skipUnless(find_spec("astropy"), "optional Astropy unavailable")
class MissionReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.query, cls.table, cls.coverage, cls.products = fake_delivery(101)
        cls.original = freeze_inputs(cls.query, cls.table, cls.coverage, cls.products)

    def test_mutable_containers_cannot_impersonate_frozen_input(self):
        x = self.original
        frame, *rest = x.exposures
        changes = [dict(exposures=list(x.exposures)), dict(track=list(x.track)),
                   dict(track=(list(x.track[0]), *x.track[1:]))]
        for field in ("crval", "crpix", "cd", "shape", "pixels", "mask"):
            value = getattr(frame, field)
            alias = bytearray(value) if type(value) is bytes else list(value)
            changes.append(dict(exposures=(replace(frame, **{field: alias}), *rest)))
        for index, patch in enumerate(changes):
            with self.subTest(index=index), self.assertRaises(ValueError):
                verify_inputs(replace(x, **patch), x.sha256)
            with self.subTest(index=index, operation="bind"), self.assertRaises(ValueError):
                mission_tools(replace(x, **patch), x.sha256)

    def test_conflicting_generated_header_semantics_are_not_silently_lost(self):
        from astropy.io import fits
        for field, value in (("TELESCOP", "Earth"), ("OBSERVER", "Earth"), ("RADESYS", "FK5"),
                             ("TIMEZERO", 1.), ("BJDREF", 2457001), ("MJDREF", 2457001.),
                             ("LONPOLE", 45.), ("A_ORDER", 2), ("TIMEOFFS", 1.), ("WCSAXES", 3)):
            with offline_coordinates(), fits.open(BytesIO(self.products[0])) as hdus:
                hdus[0].header[field] = value
                out = BytesIO()
                hdus.writeto(out)
            with self.subTest(field=field), self.assertRaises(ValueError):
                freeze_inputs(self.query, self.table, self.coverage, (out.getvalue(), *self.products[1:]))
