"""Versioned local evidence, with content-addressed input validation."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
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


def _distinct_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate checkpoint key")
    return result


def _read_object(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("expected an unaliased checkpoint file")
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_distinct_keys)
    if type(data) is not dict:
        raise ValueError("expected a checkpoint object")
    return data


class DurableSnapshot:
    """Serialize cooperating POSIX writers and keep an independent durable head.

    The .ledger file commits first. A crash can only leave the projection
    one generation behind. Repair that exact predecessor, reject any other
    rollback or rewrite. Custody of the ledger is required: a coordinated
    restore of *both* files needs an external controller to detect.
    """

    def __init__(self, path, advances):
        self.path = Path(path).absolute()
        self.head = self.path.with_name(self.path.name + ".ledger")
        self.advances = advances

    def _successor(self, before, after):
        """A claimed predecessor hash alone cannot authorize a repair."""
        if digest({k: v for k, v in before.items() if k not in ("records", "sha256")}) != digest(
                {k: v for k, v in after.items() if k not in ("records", "sha256")}):
            return False
        old, new = before.get("records"), after.get("records")
        if type(old) is not list or type(new) is not list or not new or type(new[-1]) is not dict:
            return False
        if len(new) == len(old) + 1:
            return digest(old) == digest(new[:-1]) and self.advances(None, new[-1])
        return (len(old) == len(new) and type(old[-1]) is dict
                and digest(old[:-1]) == digest(new[:-1]) and self.advances(old[-1], new[-1]))

    @contextmanager
    def locked(self, *, create=False):
        if create:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        # Both regular files change inode during atomic replacement.
        fd = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            if create and (os.path.lexists(self.path) or os.path.lexists(self.head)):
                raise FileExistsError(self.path)
            yield fd
        finally:
            os.close(fd)

    def read(self, fd):
        try:
            head = _read_object(self.head)
            signature = head.pop("sha256", None)
            if (head.keys() != {"current", "previous"} or digest(head) != signature
                    or type(head["current"]) is not dict):
                raise ValueError("invalid checkpoint ledger")
            current = head["current"]
            prior = head["previous"]
            if os.path.lexists(self.path):
                projection = _read_object(self.path)
                revision = digest(projection)
                if revision == digest(current):
                    return current
                if revision != prior or not self._successor(projection, current):
                    raise ValueError("checkpoint rollback or inconsistent projection")
            elif prior is not None or current.get("records") != []:
                raise FileNotFoundError(self.path)
            # No action can proceed from the stale projection.
            atomic_write(self.path, current)
            os.fsync(fd)
            return current
        except RecursionError as exc:
            raise ValueError("excessive checkpoint nesting") from exc

    def write(self, fd, value, previous, *, commit=atomic_write):
        """Caller owns the lock and checked previous against read() under it."""
        head = dict(current=value, previous=previous)
        commit(self.head, dict(head, sha256=digest(head)))
        os.fsync(fd)
        atomic_write(self.path, value)
        os.fsync(fd)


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
