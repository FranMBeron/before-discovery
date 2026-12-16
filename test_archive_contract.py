"""Offline acquisition parser tests with invented rows and provenance."""
from copy import deepcopy
import unittest

from archives import parse_coverage, parse_horizons
from test_archives import HORIZONS


FIRST = "2019-May-21 00:00"
ROW = FIRST + "  17 37 11.72 -44 44 04.4"
SECOND = "2019-May-21 00:30"
THIRD = "2019-May-21 01:00"
GRID = HORIZONS.replace(ROW, "\n".join(ROW.replace(FIRST, x) for x in (FIRST, SECOND, THIRD)))


class ArchiveContractTests(unittest.TestCase):
    def reject(self, *texts):
        for text in texts:
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_horizons({"result": text}, FIRST)

    def test_duplicate_or_conflicting_header_is_ambiguous(self):
        for header in HORIZONS.splitlines()[:4] + [
                " Center body name: Earth (399) {source: invented}",
                "CENTER  BODY NAME : Earth (399)", "Center body name : Other",
                "Center-site name: GEOCENTRIC", "Observer: Earth (399)",
                "Step-size: 120 minutes", "Stop time : A.D. 2019-May-21 00:30:00 UT",
                "Target body name: unrelated {source: invented}",
                "Date__(TDB)__HR:MN R.A._____(ICRF)_____DEC",
                "Start time : A.D. 2019-May-20 00:00:00.0000 UT"]:
            self.reject(header + "\n" + GRID, GRID + header + "\n")
        self.reject(GRID.replace("JPL#2", "  "),
                    GRID.replace("TESS_MERGED", "  "),
                    GRID.replace("{source: TESS_MERGED}", "{source: TESS_MERGED} Earth"),
                    GRID.replace("$$SOE", "prefix $$SOE"),
                    GRID.replace("$$EOE", "$$EOE\n$$SOE"),
                    GRID.replace("$$SOE", "$$END").replace("$$EOE", "$$SOE").replace("$$END", "$$EOE"))

    def test_bad_coordinate_or_epoch_in_any_row_is_rejected(self):
        for coords in ("24 00 00 +00 00 00", "23 60 00 -01 55 33", "23 59 60 -01 59 59",
                       "00 00 00 +90 00 01", "00 00 00 -91 00 00", "00 00 00 +01 60 01",
                       "00 00 00 -90 00 60", "00 00 00 30 00 00", "NaN", "x 1 2 3 4 5",
                       "00 00 00.1 +90 00 00 extra", "00 00 inf +00 00 00"):
            self.reject(GRID.replace(ROW.replace(FIRST, SECOND), SECOND + " " + coords))
        for epoch in (FIRST, THIRD, "2019-May-21 00:29", "2019-May-21 00:60",
                      "2019-May-32 00:30", "2019-May-20 23:30", "2019-May-21 24:30"):
            self.reject(GRID.replace(SECOND, epoch))
        self.reject(GRID.replace("00:00:00.0000 UT", "00:01:00.0000 UT"),
                    GRID.replace("00:00:00.0000 UT", "00:00:00.1000 UT"),
                    GRID.replace("00:00:00.0000 UT", "00:00:00.0000 TDB"),
                    GRID.replace("$$EOE", "\n$$EOE"))

    def test_boundaries_and_exact_requested_grid(self):
        text = GRID.replace("17 37 11.72 -44 44 04.4", "23 59 59.99 -90 00 00")
        parsed = parse_horizons({"result": text}, FIRST, step_minutes=30, count=3)
        self.assertEqual(parsed["observer_solution"], "TESS_MERGED")
        self.assertEqual(len(parsed["samples"]), 3)
        self.assertEqual(parsed["samples"][2]["epoch"], THIRD)
        self.assertAlmostEqual(parsed["samples"][0]["dec_deg"], -90)
        self.assertAlmostEqual(parsed["samples"][0]["ra_deg"], 360 - 0.01 / 240)
        for kwargs in (dict(step_minutes=15), dict(count=4), dict(count=True), dict(step_minutes=0)):
            with self.assertRaises(ValueError):
                parse_horizons({"result": GRID}, FIRST, **kwargs)

    def test_bad_envelopes_and_coverage_identity(self):
        good = dict(sector="0012", camera="1", ccd=2, sectorName="tess-s0012-1-2")
        response = dict(results=[deepcopy(good)])
        snapshot = parse_coverage(response, 12)
        response["results"][0]["camera"] = 4
        self.assertEqual(snapshot, good)
        for bad in (None, {}, {"result": None}, {"result": GRID, "error": "ambiguous"}):
            with self.assertRaises(ValueError):
                parse_horizons(bad, FIRST)
        for bad in (None, [], {"results": {}}, {"results": [None]},
                    {"results": [dict(good, sector=12.0), good]},
                    {"results": [dict(good, ccd=True)]}, {"results": [dict(good, camera=1.0)]},
                    {"results": [dict(good, sectorName="tess-s0012-1-3")]}):
            with self.assertRaises(ValueError):
                parse_coverage(bad, 12)
