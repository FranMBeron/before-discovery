"""Narrow read-only parsers for Horizons and TESScut coverage responses."""
import re


def parse_horizons(payload, expected_epoch):
    text = payload.get('result', '')
    targets = re.findall(r'^Target body name:\s*\(2026 ED138\)\s*\{source:\s*([^}]+)\}', text, re.M)
    observers = re.findall(r'^Center body name:\s*TESS \(spacecraft\) \(-95\)\s*\{source:\s*([^}]+)\}', text, re.M)
    if len(targets) != 1 or len(observers) != 1 or text.count('$$SOE') != 1 or text.count('$$EOE') != 1:
        raise ValueError('ambiguous target, observer or ephemeris')
    if 'Date__(UT)__HR:MN' not in text or 'R.A._____(ICRF)_____DEC' not in text:
        raise ValueError('unexpected time scale or frame')
    rows = text.split('$$SOE')[1].split('$$EOE')[0].strip().splitlines()
    if not rows or not rows[0].strip().startswith(expected_epoch + ' '):
        raise ValueError('unexpected epoch')
    return {'target': '2026 ED138', 'solution': targets[0].strip(), 'observer': 'TESS (-95)', 'frame': 'ICRF', 'time_scale': 'UT', 'rows': rows}


def parse_coverage(payload, sector):
    matches = [row for row in payload.get('results', []) if str(row.get('sector', '')).isdigit() and int(row['sector']) == sector]
    if len(matches) != 1:
        raise ValueError('missing or ambiguous sector coverage')
    row = matches[0]
    if any(str(row.get(k, '')) not in ('1', '2', '3', '4') for k in ('camera', 'ccd')):
        raise ValueError('invalid detector')
    expected = 'tess-s%04d-%s-%s' % (sector, row['camera'], row['ccd'])
    if row.get('sectorName') != expected:
        raise ValueError('inconsistent detector identity')
    return row
