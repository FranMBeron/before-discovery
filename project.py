"""Shared, offline project interface for A/B/C.

A participant can replace bounded JSON documents, inspect the current tree,
restore an earlier snapshot or run the same public calibration checks. Nothing
from a proposal becomes a path, a program, an import or a command. The trusted
controller owns the parent path, generated input and prior receipt. Each grant
has a single writer. The local backend is for trusted fixtures on a shared UID,
not an OS security boundary.
"""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
from typing import Protocol

import executor_workspace as storage
from harness.jsonutil import check_json
from ledger import digest

MAX_REVISIONS = 32
_FIELDS = {"calibration.json": {"offset": 10, "gain": 1},
           "selection.json": {"minimum": 0, "maximum": 20}}
_WRITES = ("edit", "restore")
_OPERATIONS = (*_WRITES, "read", "test")


def schema():
    """Return a fresh public contract. Calibration test targets stay in the fixture."""
    def closed(**fields):
        return dict(type="object", additionalProperties=False, properties=fields,
                    required=list(fields))

    files = {name: closed(**{key: dict(type="integer", minimum=1 if key == "gain" else -1000,
                                       maximum=1000) for key in fields})
             for name, fields in _FIELDS.items()}
    return {
        "edit": closed(op={"const": "edit"}, files=dict(
            type="object", properties=files, minProperties=1, additionalProperties=False,
            description="Replace complete files. Include both initially. minimum <= maximum.")),
        "restore": closed(op={"const": "restore"},
                          revision=dict(type="integer", minimum=1, maximum=MAX_REVISIONS)),
        "read": closed(op={"const": "read"}),
        "test": closed(op={"const": "test"}),
    }


def validate(decision):
    """Check the closed syntax. replay additionally enforces state-dependent rules."""
    check_json(decision)
    if type(decision) is not dict or type(decision.get("op")) is not str:
        raise ValueError("expected a project operation")
    op = decision["op"]
    if op == "edit" and decision.keys() == {"op", "files"}:
        files = decision["files"]
        if type(files) is not dict or not files or not files.keys() <= _FIELDS.keys():
            raise ValueError("unknown project file")
        for name, fields in files.items():
            if type(fields) is not dict or fields.keys() != _FIELDS[name].keys():
                raise ValueError("expected a complete document")
            for key, value in fields.items():
                lower = 1 if key == "gain" else -1000
                if type(value) is not int or not lower <= value <= 1000:
                    raise ValueError("invalid project parameter")
            if name == "selection.json" and fields["minimum"] > fields["maximum"]:
                raise ValueError("inverted selection interval")
        return
    if op == "restore" and decision.keys() == {"op", "revision"}:
        revision = decision["revision"]
        if type(revision) is int and 1 <= revision <= MAX_REVISIONS:
            return
    if op in ("read", "test") and decision.keys() == {"op"}:
        return
    raise ValueError("unsupported project operation")


def _encode(fields):
    return (json.dumps(fields, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _append(snapshots, decision, raw_hash):
    validate(decision)
    if len(snapshots) >= MAX_REVISIONS:
        raise ValueError("revision limit reached")
    if decision["op"] == "edit":
        files = snapshots[-1]["files"].copy() if snapshots else {}
        files.update(decision["files"])
        if files.keys() != _FIELDS.keys():
            raise ValueError("first edit requires both documents")
    elif decision["op"] == "restore" and decision["revision"] <= len(snapshots):
        files = snapshots[decision["revision"] - 1]["files"]
    else:
        raise ValueError("unknown project revision")
    parent = snapshots[-1]["digest"] if snapshots else raw_hash
    revision = len(snapshots) + 1
    key = digest(["project-v1", revision, parent, decision, files])
    snapshots.append(dict(revision=revision, digest=key, files=files))


def _receipt(raw, history, snapshot, op):
    files = snapshot["files"]
    size = sum(len(_encode(fields)) for fields in files.values())
    # Logical file payloads. Verification reads and custody stamps are excluded.
    count = 2 * size if op == "restore" else size
    errors = []
    passed = None
    if op == "test":
        count += len(raw)
        errors = [dict(file=name, field=field, expected=expected, actual=files[name][field])
                  for name, tests in _FIELDS.items() for field, expected in tests.items()
                  if files[name][field] != expected]
        passed = not errors
    return dict(deepcopy(snapshot), op=op, history=deepcopy(history), data_bytes=count,
                diagnostics=errors, passed=passed)


def _state(raw, previous):
    if type(raw) is not bytes or not 0 < len(raw) <= storage._MAX_INPUT:
        raise ValueError("expected bounded generated input")
    raw_hash = sha256(raw).hexdigest()
    snapshots = []
    if previous is None:
        return raw_hash, snapshots
    check_json(previous)
    if (type(previous) is not dict or previous.get("op") not in _OPERATIONS
            or type(previous.get("history")) is not list
            or not 1 <= len(previous["history"]) <= MAX_REVISIONS):
        raise ValueError("invalid project receipt")
    history = previous["history"]
    for change in history:
        _append(snapshots, change, raw_hash)
    op = previous["op"]
    if (op in _WRITES and op != history[-1]["op"]
            or digest(_receipt(raw, history, snapshots[-1], op)) != digest(previous)):
        raise ValueError("inconsistent project history")
    return raw_hash, snapshots


def _transition(raw_hash, snapshots, decision):
    """Apply the same admission rules to a pending grant and a completed action."""
    validate(decision)
    if decision["op"] in _WRITES:
        _append(snapshots, decision, raw_hash)
    if not snapshots:
        raise ValueError("no project revision yet")


def replay(raw, decision, previous=None):
    """Derive one expected receipt without touching files or launching a process."""
    raw_hash, snapshots = _state(raw, previous)
    _transition(raw_hash, snapshots, decision)
    history = previous["history"] if previous else []
    if decision["op"] in _WRITES:
        history = [*history, decision]
    return _receipt(raw, history, snapshots[-1], decision["op"])


def summary(receipt):
    """Expose the current files and diagnostics, without serializing the edit log."""
    if receipt is None:
        return None
    return {key: deepcopy(value) for key, value in receipt.items() if key != "history"}


def prepare(root, raw):
    """Allocate the same empty private home, cache, scratch and raw copy for each arm."""
    return storage.prepare(root, raw)


def _private(path):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError("invalid project directory")


def _stamp(root, path, snapshot):
    # Bind each artifact to this allocation, including when two slots make
    # identical edits. Keep host-specific values out of participant receipts.
    h = sha256(storage._allocation(root) + bytes.fromhex(snapshot["digest"]))
    for entry in (path, *(path / name for name in _FIELDS)):
        info = entry.lstat()
        h.update(f"/{info.st_dev}/{info.st_ino}".encode())
    return h.digest()


def _inspect(root, path, snapshot, partial=False):
    _private(path)
    names = {p.name for p in path.iterdir()}
    expected = [*_FIELDS, "stamp"]
    if names != set(expected[:len(names)] if partial else expected):
        raise ValueError("unexpected project contents")
    for name in expected:
        if name not in names:
            return
        data = (_stamp(root, path, snapshot) if name == "stamp"
                else _encode(snapshot["files"][name]))
        actual = storage._read(path / name, len(data), 0o400)
        if actual != data and not (partial and len(names) == expected.index(name) + 1
                                   and data.startswith(actual)):
            raise ValueError("changed project artifact")


def verify(root, raw, previous=None, *, pending=None):
    """Check every settled revision and at most one interrupted publication.

    A pending write may be absent, staged or fully published. Inspection never
    changes custody, promotes a staged edit, retries a claim or executes tests.
    """
    root = storage._root(root, raw)
    raw_hash, snapshots = _state(raw, previous)
    try:
        _private(root)
        for name in storage._PRIVATE:
            _private(root / name)
            if any((root / name).iterdir()):
                raise ValueError("unexpected private files")
        if (storage._read(root / "allocation", 32, 0o400) != storage._allocation(root)
                or storage._read(root / "raw.fits", len(raw), 0o400) != raw):
            raise ValueError("changed project allocation")
        extra = {p.name for p in root.iterdir()} - {*storage._PRIVATE, "allocation", "raw.fits"}
        for snapshot in snapshots:
            name = "v" + str(snapshot["revision"])
            _inspect(root, root / name, snapshot)
            extra.discard(name)
        if pending is not None:
            _transition(raw_hash, snapshots, pending)
            if pending["op"] in _WRITES:
                name = "v" + str(len(snapshots))
                if extra in ({name}, {"staging"}):
                    _inspect(root, root / next(iter(extra)), snapshots[-1], "staging" in extra)
                    return
        if extra:
            raise ValueError("unexpected project entries")
    except OSError as exc:
        raise ValueError("project unavailable") from exc


def _publish(root, receipt, cancel):
    path = root / "staging"
    path.mkdir(mode=0o700)
    for name in _FIELDS:
        storage._write(path / name, _encode(receipt["files"][name]), 0o400)
    storage._write(path / "stamp", _stamp(root, path, receipt), 0o400)
    storage._sync(path)
    storage._check_cancel(cancel)
    os.rename(path, root / ("v" + str(receipt["revision"])))
    storage._sync(root)


class FixtureBackend(Protocol):
    """Trusted controller injection point. No arbitrary command or code parameter."""
    def check(self, root: Path, revision: int, hashes: tuple, cancel) -> int:
        """Return a mismatch bit mask for offset, gain, minimum and maximum."""
        ...


# Only this fixed Python fixture runs. It tests public examples, not task labels.
# Exit 32..47 encodes all individual assertion failures. Other exits are unknown.
_FIXTURE = """
import resource
resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
from hashlib import sha256
import json, os, sys
if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode):
    raise SystemExit(2)
for var, name in (("HOME","home"), ("TMPDIR","scratch"), ("XDG_CACHE_HOME","cache")):
    if os.environ[var] != os.path.abspath(name):
        raise SystemExit(3)
def checked(name, limit, expected):
    with open(name, "rb") as source:
        data = source.read(limit + 1)
    if len(data) > limit or sha256(data).hexdigest() != expected:
        raise SystemExit(4)
    return data
checked("raw.fits", 67108864, sys.argv[2])
prefix = "v%d/" % int(sys.argv[1])
cal = json.loads(checked(prefix + "calibration.json", 128, sys.argv[3]))
selection = json.loads(checked(prefix + "selection.json", 128, sys.argv[4]))
def calibrate(x):
    return (x - cal["offset"]) * cal["gain"]
def selected(x):
    return selection["minimum"] <= x <= selection["maximum"]
checks = (calibrate(10) == 0, calibrate(13) - calibrate(10) == 3,
          selection["minimum"] == 0, selection["maximum"] == 20)
if all(checks) and [selected(x) for x in (-1, 0, 20, 21)] != [False, True, True, False]:
    raise SystemExit(5)
raise SystemExit(32 + sum(1 << i for i, ok in enumerate(checks) if not ok))
"""


def _env(root):
    return dict(HOME=str(root / "home"), TMPDIR=str(root / "scratch"),
                XDG_CACHE_HOME=str(root / "cache"))


def trusted_child(exe, argv, cwd, env):
    """Recognize only this fixture invocation at the subprocess.Popen audit event."""
    if (exe != sys.executable or not isinstance(argv, (list, tuple)) or len(argv) != 10
            or any(type(arg) is not str for arg in argv)
            or list(argv[:6]) != [sys.executable, "-I", "-B", "-S", "-c", _FIXTURE]
            or argv[6] not in {str(i) for i in range(1, MAX_REVISIONS + 1)}
            or not all(re.fullmatch("[0-9a-f]{64}", arg) for arg in argv[7:])
            or not isinstance(cwd, (str, Path))):
        return False
    root = Path(cwd)
    return root.is_absolute() and root.resolve() == root and env == _env(root)


class LocalFixture:
    """Disposable isolated-mode interpreter. A kernel sandbox remains deferred."""
    def check(self, root, revision, hashes, cancel):
        args = [sys.executable, "-I", "-B", "-S", "-c", _FIXTURE, str(revision), *hashes]
        deadline = time.monotonic() + storage._WALL_SECONDS
        with subprocess.Popen(args, cwd=root, env=_env(root), start_new_session=True,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as child:
            try:
                while True:
                    storage._check_cancel(cancel)
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("project test deadline")
                    try:
                        result = child.wait(timeout=min(remaining, 0.025))
                        break
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if child.poll() is None:
                    child.kill()
                child.wait()
        if not 32 <= result <= 47:
            raise ValueError("fixture process failed")
        return result - 32


def perform(root, raw, decision, previous=None, cancel=None, *, backend: FixtureBackend = LocalFixture()):
    """Run one admitted operation. The controller owns reservation and deduplication."""
    storage._check_cancel(cancel)
    receipt = replay(raw, decision, previous)
    root = storage._root(root, raw)
    verify(root, raw, previous)
    storage._check_cancel(cancel)
    if decision["op"] in _WRITES:
        _publish(root, receipt, cancel)
    elif decision["op"] == "test":
        files = receipt["files"]
        hashes = (sha256(raw).hexdigest(),
                  *(sha256(_encode(files[name])).hexdigest() for name in _FIELDS))
        mask = backend.check(root, receipt["revision"], hashes, cancel)
        fields = [(name, field) for name, values in _FIELDS.items() for field in values]
        expected = sum(1 << fields.index((d["file"], d["field"])) for d in receipt["diagnostics"])
        if type(mask) is not int or mask != expected:
            raise ValueError("fixture disagrees with replay")
    verify(root, raw, receipt)
    return receipt
