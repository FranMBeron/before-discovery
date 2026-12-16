"""A common, closed file interface for the offline executor.

The only editable artifact is a calibration policy. Its bytes come from
this module, never from a proposal. Only the fixed Python fixture runs.
Private directories and integrity checks guard against accidental leakage
between trusted local workers. They are not a hostile-code sandbox.
"""
from hashlib import sha256
import os
from pathlib import Path
import stat
import subprocess
import sys
import time


_PRIVATE = ("home", "cache", "scratch")
_POLICIES = (b'{"subtract_pedestal":false}\n', b'{"subtract_pedestal":true}\n')
_MAX_INPUT = 64 * 1024 * 1024
_WALL_SECONDS = 5

# No scripts, arguments, Python paths or filenames supplied by participants.
# Distinct exit statuses separate an assertion failure from an interpreter
# crash. Verify the bytes actually opened in the child before using them.
_FIXTURE = """
import resource
resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
from hashlib import sha256
import json
import os
import sys
import unittest

if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode):
    raise SystemExit(2)
for name, subdir in (("HOME", "home"), ("TMPDIR", "scratch"), ("XDG_CACHE_HOME", "cache")):
    if os.environ[name] != os.path.abspath(subdir):
        raise SystemExit(3)
with open("raw.fits", "rb") as source:
    raw = source.read(67108865)
with open("policy.json", "rb") as source:
    policy = source.read(128)
if [sha256(data).hexdigest() for data in (raw, policy)] != sys.argv[1:]:
    raise SystemExit(4)

class Calibration(unittest.TestCase):
    def test_known_pedestal(self):
        offset = 10 if json.loads(policy)["subtract_pedestal"] else 0
        self.assertEqual([x - offset for x in (13, 10, 8)], [3, 0, -2])

result = Calibration("test_known_pedestal").run()
if result.testsRun != 1 or result.errors or result.skipped:
    raise SystemExit(5)
raise SystemExit(42 if result.failures else 0)
"""


def _root(root, raw):
    if type(raw) is not bytes or not 0 < len(raw) <= _MAX_INPUT:
        raise ValueError("expected bounded generated input")
    path = Path(root).absolute()
    # Darwin exposes its temporary directories through /var and /tmp.
    if sys.platform == "darwin" and path.parts[1:2] in (("var",), ("tmp",)):
        path = Path("/private").joinpath(*path.parts[1:])
    if path.resolve() != path:
        raise ValueError("aliased workspace")
    return path


def _write(path, data, mode):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "wb") as stream:
        os.fchmod(stream.fileno(), mode)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _sync(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _allocation(root, destination=None):
    # Detect swapping even empty private homes or another slot's identical raw
    # copy. This local binding does not attest a coordinated rewrite.
    h = sha256(os.fsencode(destination or root))
    for item in (root, *(root / name for name in _PRIVATE), root / "raw.fits"):
        info = item.lstat()
        h.update(f"/{info.st_dev}/{info.st_ino}".encode())
    return h.digest()


def prepare(root, raw):
    """Allocate once. Return the logical input bytes staged."""
    root = _root(root, raw)
    if os.path.lexists(root):
        raise FileExistsError(root)
    # A partial allocation is never visible at the worker path. A lost
    # claim leaves its staging directory quarantined for reconciliation.
    staging = root.with_name("." + root.name + ".staging")
    staging.mkdir(mode=0o700)
    for name in _PRIVATE:
        (staging / name).mkdir(mode=0o700)
    _write(staging / "raw.fits", raw, 0o400)
    _write(staging / "allocation", _allocation(staging, root), 0o400)
    _sync(staging)
    os.rename(staging, root)
    _sync(root.parent)
    verify(root, raw)
    return len(raw)


def _read(path, bound, mode):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != mode
            or info.st_size > bound):
        raise ValueError("invalid workspace file")
    with path.open("rb") as stream:
        return stream.read(bound + 1)


def _inspect(root, raw, pending=None):
    try:
        for path in (root, *(root / name for name in _PRIVATE)):
            info = path.lstat()
            if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o700
                    or (path != root and any(path.iterdir()))):
                raise ValueError("invalid private directory")
        names = {p.name for p in root.iterdir()}
        if names - {*_PRIVATE, "allocation", "raw.fits", "policy.json", "policy.new"}:
            raise ValueError("unexpected workspace entries")
        if (_read(root / "allocation", 32, 0o400) != _allocation(root)
                or _read(root / "raw.fits", len(raw), 0o400) != raw):
            raise ValueError("workspace binding changed")
        if "policy.new" in names:
            if (pending is None or not _POLICIES[pending].startswith(
                    _read(root / "policy.new", 128, 0o600))):
                raise ValueError("unexpected interrupted edit")
        if "policy.json" in names:
            return _POLICIES.index(_read(root / "policy.json", 128, 0o600))
    except OSError as exc:
        raise ValueError("workspace unavailable") from exc
    return None


def _valid(value):
    return type(value) is int and value in (0, 1)


def verify(root, raw, expected=None, *, pending=None):
    """Check the settled policy or one unresolved edit. Never commit on replay."""
    if any(v is not None and not _valid(v) for v in (expected, pending)):
        raise ValueError("invalid policy binding")
    actual = _inspect(_root(root, raw), raw, pending)
    if actual != expected and (pending is None or actual != pending):
        raise ValueError("unexpected policy revision")
    return actual


def _check_cancel(cancel):
    if cancel is not None and (cancel() if callable(cancel) else cancel.is_set()):
        raise InterruptedError("workspace cancelled")


def _test(root, raw_hash, policy_hash, cancel):
    env = dict(HOME=str(root / "home"), TMPDIR=str(root / "scratch"),
               XDG_CACHE_HOME=str(root / "cache"))
    args = [sys.executable, "-I", "-B", "-S", "-c", _FIXTURE, raw_hash, policy_hash]
    deadline = time.monotonic() + _WALL_SECONDS
    with subprocess.Popen(args, cwd=root, env=env, start_new_session=True,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as child:
        try:
            while True:
                _check_cancel(cancel)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("workspace deadline")
                if child.poll() is not None:
                    break
                try:
                    child.wait(timeout=min(remaining, 0.025))
                except subprocess.TimeoutExpired:
                    continue
        finally:
            # The trusted fixture has no descendants.
            if child.poll() is None:
                child.kill()
            child.wait()
    if child.returncode not in (0, 42):
        raise ValueError("fixture process failed")
    return child.returncode == 0


def perform(root, raw, decision, cancel=None):
    """Return deterministic evidence for one previously admitted operation.

    Count logical file payloads, excluding the controller's integrity checks.
    An edit writes the configured bytes, a read opens them and a test reads
    both the policy and raw input. The controller measures time separately.
    """
    if (type(decision) is not dict or decision.keys() != {"op", "value"}
            or type(decision["op"]) is not str or decision["op"] not in ("edit", "read", "test")
            or not _valid(decision["value"]) or (decision["op"] != "edit" and decision["value"])):
        raise ValueError("invalid workspace operation")
    op = decision["op"]
    _check_cancel(cancel)
    root = _root(root, raw)
    value = _inspect(root, raw)
    _check_cancel(cancel)
    if op == "edit":
        value = decision["value"]
        _write(root / "policy.new", _POLICIES[value], 0o600)
        os.replace(root / "policy.new", root / "policy.json")
        _sync(root)
    elif value is None:
        raise ValueError("missing policy")
    policy = _POLICIES[value]
    evidence = dict(op=op, value=value, digest=sha256(policy).hexdigest(),
                    data_bytes=len(policy))
    if op == "test":
        evidence["raw_sha256"] = sha256(raw).hexdigest()
        evidence["passed"] = _test(root, evidence["raw_sha256"], evidence["digest"], cancel)
        evidence["data_bytes"] += len(raw)
    verify(root, raw, value)
    return evidence


def replay(raw, decision, previous):
    """Check deterministic fixture receipts without launching a child."""
    op = decision["op"]
    value = decision["value"] if op == "edit" else previous
    if not _valid(value) or op not in ("edit", "read", "test"):
        raise ValueError("invalid policy history")
    policy = _POLICIES[value]
    result = dict(op=op, value=value, digest=sha256(policy).hexdigest(),
                  data_bytes=len(policy))
    if op == "test":
        result.update(raw_sha256=sha256(raw).hexdigest(), passed=value == 1,
                      data_bytes=len(policy) + len(raw))
    return result
