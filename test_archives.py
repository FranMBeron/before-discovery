import unittest
import archives

HORIZONS = '''Target body name: (2026 ED138) {source: JPL#2}
Center body name: TESS (spacecraft) (-95) {source: TESS_MERGED}
Start time : A.D. 2019-May-21 00:00:00.0000 UT
 Date__(UT)__HR:MN R.A._____(ICRF)_____DEC
$$SOE
 2019-May-21 00:00  17 37 11.72 -44 44 04.4
$$EOE
'''

class ArchiveTests(unittest.TestCase):
    def test_horizons_identity_observer_epoch(self):
        value = archives.parse_horizons({'result': HORIZONS}, '2019-May-21 00:00')
        self.assertEqual(value['solution'], 'JPL#2')
        for bad in (HORIZONS.replace('2026 ED138', 'other'), HORIZONS.replace('TESS (spacecraft) (-95)', 'Earth (399)'), HORIZONS.replace('2019-May-21 00:00  ', '2019-May-22 00:00  ')):
            with self.assertRaises(ValueError):
                archives.parse_horizons({'result': bad}, '2019-May-21 00:00')

    def test_coverage_must_be_unique_and_does_not_claim_calibration(self):
        row = {'sector': '0012', 'camera': '1', 'ccd': '2', 'sectorName': 'tess-s0012-1-2'}
        self.assertEqual(archives.parse_coverage({'results': [row]}, 12), row)
        with self.assertRaises(ValueError): archives.parse_coverage({'results': [row, row]}, 12)
        with self.assertRaises(ValueError): archives.parse_coverage({'results': []}, 12)
