"""Versioned local evidence, with content-addressed input validation."""
import hashlib
import json
import os
from pathlib import Path
import tempfile


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def file_digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def make_manifest(metadata, inputs):
    body = {'schema': 1, 'metadata': metadata,
            'inputs': {name: {'path': str(Path(path).resolve()), 'sha256': file_digest(path)}
                       for name, path in sorted(inputs.items())}}
    return dict(body, sha256=digest(body))


def verify_manifest(manifest):
    body = {k: v for k, v in manifest.items() if k != 'sha256'}
    if body.get('schema') != 1 or digest(body) != manifest.get('sha256'):
        raise ValueError('invalid manifest digest or schema')
    for item in body['inputs'].values():
        if file_digest(item['path']) != item['sha256']:
            raise ValueError('input digest changed')


def atomic_write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as f:
            name = f.name
            json.dump(value, f, indent=2, allow_nan=False)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


def write_manifest(path, manifest):
    verify_manifest(manifest)
    atomic_write(path, manifest)


def record_trial(path, manifest, trial):
    verify_manifest(manifest)
    path = Path(path)
    data = json.loads(path.read_text()) if path.exists() else {'schema': 1, 'trials': []}
    if data.get('schema') != 1:
        raise ValueError('unsupported ledger schema')
    data['trials'].append({'manifest_sha256': manifest['sha256'], 'trial': trial})
    atomic_write(path, data)


def valid_trials(path, manifest):
    verify_manifest(manifest)
    data = json.loads(Path(path).read_text())
    if data.get('schema') != 1:
        raise ValueError('unsupported ledger schema')
    return [row['trial'] for row in data['trials'] if row['manifest_sha256'] == manifest['sha256']]
