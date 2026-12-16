import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ledger


class LedgerTest(unittest.TestCase):
    def test_resume_checks_inputs_and_invalidates_changed_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'source.txt'
            source.write_text('first')
            manifest = ledger.make_manifest({'target': '2026 ED138'}, {'image': source})
            ledger.write_manifest(root / 'manifest.json', manifest)
            ledger.record_trial(root / 'ledger.json', manifest, {'status': 'complete', 'costs': {'cpu_seconds': None}})
            self.assertEqual(len(ledger.valid_trials(root / 'ledger.json', manifest)), 1)
            source.write_text('second')
            with self.assertRaises(ValueError):
                ledger.verify_manifest(manifest)
            changed = ledger.make_manifest({'target': '2026 ED138'}, {'image': source})
            self.assertEqual(ledger.valid_trials(root / 'ledger.json', changed), [])

    def test_interrupted_replace_leaves_existing_json_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'manifest.json'
            ledger.atomic_write(path, {'version': 1})
            with patch('ledger.os.replace', side_effect=OSError('interrupted')):
                with self.assertRaises(OSError):
                    ledger.atomic_write(path, {'version': 2})
            self.assertEqual(json.loads(path.read_text()), {'version': 1})
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_rejects_tampered_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'input'
            path.write_text('x')
            manifest = ledger.make_manifest({'target': '2026 ED138'}, {'image': path})
            manifest['metadata']['target'] = 'different'
            with self.assertRaises(ValueError):
                ledger.verify_manifest(manifest)
