"""Isolated, read-only adapter for the pinned Python investigation exercise."""
from hashlib import sha256
import json
from pathlib import Path
import sys


REVISION = "083892690dab25c1fe2c32a46386229089912890"
INVENTORY = "07f7e4b616997380b0ab8ed39577d41cacddf3de59bdb43b334b95f818ea3eec"
STOPS = ("prepared:0:retry", "recorded:1:coding", "settled:2:tool",
         "claimed:10:provider", "returned:11:coding")


def inventory(base):
    files = {}
    for folder in (base, base / "harness"):
        if folder.is_symlink():
            raise ValueError("unexpected source link")
        for path in folder.glob("*.py"):
            if path.is_symlink() or not path.is_file():
                raise ValueError("expected regular Python sources")
            files[str(path.relative_to(base))] = path.read_bytes()
    hashes = {k: sha256(v).hexdigest() for k, v in files.items()}
    if sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest() != INVENTORY:
        raise ValueError(f"Python inventory differs from {REVISION}")
    return files


def export(base, destination):
    """Copy only the Python inventory, never the native implementation or references."""
    destination.mkdir()
    (destination / "harness").mkdir()
    for name, contents in inventory(base).items():
        (destination / name).write_bytes(contents)


def collect(path, seed):
    """Read sealed receipts and fold the actual C state with dispatch disabled."""
    from unittest.mock import patch
    import subprocess

    import executor
    import investigation
    import transport

    deps = investigation.Dependencies(provider=transport.Fixture("survey" if seed == 101 else "partition"))
    root = path / "cycle"
    pin = (path / "pin").read_text()
    slots = []
    with executor._open(root, pin, deps) as (manifest, scenes, journals), \
            patch.object(subprocess, "Popen", side_effect=AssertionError("redispatch")):
        for job, journal in zip(manifest["assignments"], journals):
            raw, _ = scenes[job["block"]]
            slot = deps.drive(pin, job, raw, manifest["limits"], root / "private" / job["session"],
                              journal, verify=True, provider_spec=manifest["provider"])
            slots.append(dict(records=journal.records, memory=slot.memory, status=journal.outcome["status"]))
        return dict(assignments=manifest["assignments"], limits=manifest["limits"], slots=slots,
                    report=json.loads((root / "report.json").read_bytes()))


def offline(event, args):
    if event.startswith(("socket.", "urllib.")):
        raise AssertionError("network access forbidden")


if __name__ == "__main__":
    sys.addaudithook(offline)
    inventory(Path.cwd())
    sys.path.insert(0, str(Path.cwd()))
    import investigation_exercise as exercise

    if tuple(":".join(map(str, stop)) for stop in exercise.STOPS) != STOPS:
        raise ValueError("unexpected interruption schedule")
    _, path, seed, adverse, phase, stop = sys.argv
    if phase == "collect":
        print(json.dumps(collect(Path(path), int(seed)), allow_nan=False, separators=(",", ":")))
    else:
        exercise.exercise(path, phase, int(seed), bool(int(adverse)), int(stop))
