import copy
import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from itertools import permutations
from pathlib import Path
from unittest.mock import patch

from benchmark import preview, validate_preview


class ProtocolTests(unittest.TestCase):
    def test_counterbalanced_paired_plan(self):
        plan = preview(seed=19)
        self.assertEqual(plan, preview(seed=19))
        self.assertNotEqual(plan, preview(seed=20))
        jobs = plan['assignments']
        self.assertEqual(len(jobs), 18)
        self.assertEqual(len({job['workspace'] for job in jobs}), 18)
        self.assertEqual(Counter(job['arm'] for job in jobs), {'A': 6, 'B': 6, 'C': 6})
        self.assertEqual({job['shared_sha256'] for job in jobs}, {plan['shared_sha256']})
        orders = [tuple(j['arm'] for j in jobs if j['block'] == i) for i in range(6)]
        self.assertCountEqual(orders, permutations('ABC'))
        self.assertEqual(plan['shared']['model'], 'gpt-6.3-astra')
        for job in jobs:
            self.assertEqual(job['tools'], job['arm'] in ('B', 'C'))
            self.assertEqual(job['harness'], job['arm'] == 'C')

    def test_reject_contamination_drift_and_missing_assignments(self):
        original = preview()
        for mutation in (
            lambda p: p.update(mode='server'),
            lambda p: p['shared'].update(model='fallback'),
            lambda p: p['shared']['limits'].update(tokens=0),
            lambda p: p['assignments'].pop(),
            lambda p: p['assignments'].reverse(),
            lambda p: p['assignments'][0].update(workspace=p['assignments'][1]['workspace']),
            lambda p: p['assignments'][0].update(tokens=42),
            lambda p: next(j for j in p['assignments'] if j['arm']=='A').update(tools=True),
            lambda p: next(j for j in p['assignments'] if j['arm']=='B').update(harness=True),
            lambda p: next(j for j in p['assignments'] if j['arm']=='C').update(harness=1),
        ):
            plan = copy.deepcopy(original)
            mutation(plan)
            with self.subTest(change=mutation), self.assertRaises(ValueError):
                validate_preview(plan)

    def test_reject_tuple_even_when_json_matches_assignment_list(self):
        plan = preview()
        plan["assignments"] = tuple(plan["assignments"])
        self.assertEqual(json.dumps(plan), json.dumps(preview()))
        with self.assertRaises(ValueError):
            validate_preview(plan)

    def test_preview_has_no_execution_side_effects(self):
        with patch('subprocess.Popen', side_effect=AssertionError), \
             patch('socket.socket', side_effect=AssertionError):
            validate_preview(json.loads(json.dumps(preview())))
        with tempfile.TemporaryDirectory() as tmp:
            cli = str(Path(__file__).with_name('benchmark.py').resolve())
            output = subprocess.check_output([sys.executable, cli], cwd=tmp, text=True)
            self.assertEqual(json.loads(output), preview())
            self.assertEqual(list(Path(tmp).iterdir()), [])
            denied = subprocess.run([sys.executable, cli, '--run'], cwd=tmp, capture_output=True)
            self.assertNotEqual(denied.returncode, 0)
