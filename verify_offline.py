"""Repeat the offline checks in a disposable export of committed Python sources."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory, gettempdir


ROOT = Path(__file__).resolve().parent


def _git(*args):
    env = dict(PATH=os.defpath, TMPDIR=gettempdir(), GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1",
               GIT_NO_REPLACE_OBJECTS="1", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return subprocess.check_output(["git", *args], cwd=ROOT, env=env)


def _export(destination):
    revision = _git("rev-parse", "--verify", "HEAD").decode().strip()
    manifest = {}
    # Never traverse other directories or include working files, links or history.
    for prefix in ("", "harness/"):
        entries = _git("ls-tree", "-z", revision + (":harness" if prefix else ""))
        for entry in entries.split(b"\0"):
            if not entry:
                continue
            metadata, name = entry.split(b"\t", 1)
            if not re.fullmatch(rb"[a-z_][a-z0-9_]*\.py", name):
                continue
            mode, kind, oid = metadata.split()
            if kind != b"blob" or mode not in (b"100644", b"100755"):
                raise ValueError("expected regular Python sources")
            filename = prefix + name.decode("ascii")
            target = destination / filename
            target.parent.mkdir(exist_ok=True)
            contents = _git("cat-file", "blob", oid.decode("ascii"))
            with target.open("xb") as stream:
                stream.write(contents)
            manifest[filename] = sha256(contents).hexdigest()
    signature = sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    if (destination / "verify_offline.py").read_bytes() != Path(__file__).read_bytes():
        raise ValueError("run the committed verification script")
    print(f"revision={revision} sources={len(manifest)} sha256={signature}", flush=True)


_GUARD = """
import sys
def offline(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'socket.sendto', 'urllib.Request',
                 'socket.gethostbyname', 'socket.gethostbyaddr', 'socket.getnameinfo', 'socket.sendmsg'):
        raise AssertionError('network access forbidden')
sys.addaudithook(offline)
sys.path.insert(0, '.')
"""
_SCIENCE = """
from astropy.utils import data
data.conf.allow_internet = False
from astropy.utils import iers
iers.conf.auto_download = False
import astropy, numpy
print(f'astropy={astropy.__version__} numpy={numpy.__version__}', flush=True)
"""
_TEST = """
import unittest
print(f'python={sys.version.split()[0]}', flush=True)
suite = unittest.defaultTestLoader.discover('.')
if not suite.countTestCases():
    raise SystemExit('No tests discovered')
result = unittest.TextTestRunner(verbosity=2 if '-v' in sys.argv else 1).run(suite)
if not result.wasSuccessful() or ('--science' in sys.argv and result.skipped):
    raise SystemExit('Incomplete verification')
"""
_CHECK = """
from benchmark import preview, validate_preview
from ledger import digest
from controller import measured_cycle, measured_sky_cycle, verify_measured, verify_measured_sky
from offline_replay import verify_cycle
from offline_campaign import exercise, verify
from collections import Counter
from itertools import permutations
from simulation import simulate
import json
seed = int(sys.argv[1])
plan = json.loads(sys.stdin.read())
validate_preview(plan)
if digest(plan) != digest(preview(seed)):
    raise SystemExit('Unexpected preview seed')
verify_cycle(simulate(seed), seed)
cycle = measured_cycle(seed)
verify_measured(json.loads(json.dumps(cycle)), seed)
trials = cycle['summary']['trials']
rows = cycle['rows']
if (cycle['plan_sha256'] != digest(plan) or cycle['live_ready'] is not False
        or len(rows) != 18 or len(trials) != 18
        or len({r['session'] for r in rows}) != 18
        or any(r['status'] != 'ok' for r in rows)
        or any(t['replay_success'] is not True or t['success'] is not False
               or t['failure_reason'] != 'unverified_limit' for t in trials)):
    raise SystemExit('Unexpected process check result')
print(json.dumps(dict(seed=seed, workers=len(rows), verified=0,
                      input_sha256=cycle['input_sha256'],
                      wall=sum(r['wall_seconds'] for r in rows),
                      worker_cpu=sum(r['worker_cpu_seconds'] for r in rows),
                      controller_cpu=sum(r['controller_cpu_seconds'] for r in rows))))
injected = bool(seed % 2)
sky = measured_sky_cycle(seed, injected=injected)
verify_measured_sky(json.loads(json.dumps(sky)), seed, injected=injected)
if (any(row['status'] != 'ok' for row in sky['rows'])
        or any(t['failure_reason'] != 'unverified_limit' or not t['replay_success']
               or t['error'] or t['false_positives'] for t in sky['summary']['trials'])):
    raise SystemExit('Unexpected sky fixture outcome')
print(json.dumps(dict(seed=seed, injected=injected, workers=len(sky['rows']), verified=0,
                      input_sha256=sky['input_sha256'],
                      wall=sum(r['wall_seconds'] for r in sky['rows']),
                      worker_cpu=sum(r['worker_cpu_seconds'] for r in sky['rows']),
                      controller_cpu=sum(r['controller_cpu_seconds'] for r in sky['rows']))))

side = 4 if seed % 2 else -4
for adverse in (False, True):
    snapshot, pins = exercise(seed, side, adverse=adverse)
    saved = json.loads(json.dumps(snapshot, allow_nan=False))
    for _ in range(2):
        verify(saved, pins, seed, side, adverse=adverse)
    jobs, rows = saved["campaign"]["assignments"], saved["rows"]
    trials = saved["summary"]["trials"]
    orders = {tuple(job["arm"] for job in jobs if job["block"] == i) for i in range(6)}
    errors = Counter(t["failure_reason"] for t in trials)
    expected = {None: 18} if not adverse else {
        None: 9, "interrupted": 4, "rejected": 1, "missing_result": 1,
        "crash": 1, "timeout": 1, "missing_replay": 1}
    if (len(rows) != 18 or len(trials) != 18 or len({r["session"] for r in rows}) != 18
            or orders != set(permutations("ABC")) or errors != expected or saved["live_ready"]):
        raise SystemExit("Unexpected coding cycle")
    recovered = pending = charged = retries = 0
    actions = set()
    for job, row, score in zip(jobs, rows, trials):
        history = row["records"]
        for action in history:
            if action["action"] in actions:
                raise SystemExit("Duplicated grant")
            actions.add(action["action"])
            if not action["settled"]:
                pending += 1
        if row["status"] != "ok":
            continue
        providers = [r for r in history if r["kind"] in ("provider", "retry")]
        cost = sum(r["receipt"]["usage"]["cost"] for r in history)
        retry = sum(r["kind"] == "retry" for r in providers)
        if len(providers) != 6 + retry or cost != 12 + 2*retry:
            raise SystemExit("Invalid provider or retry charge")
        charged += cost
        retries += retry
        if job["arm"] == "C":
            path = [r["payload"]["arguments"]["dx"] for r in history if r["kind"] == "tool"]
            if path != [0, 2, -2, side]:
                raise SystemExit("Unexpected C evidence history")
            recovered += row["generation"]
    if (recovered, retries, pending) != ((3, 2, 7) if adverse else (0, 0, 0)):
        raise SystemExit("Recovery counts do not match injected faults")
    print(json.dumps(dict(seed=seed, coding_slots=len(rows), side=side, adverse=adverse,
                          orders=len(orders), recovered=recovered, unresolved=pending, retries=retries,
                          replay_passes=2, completed_script_charges=charged, action_ids=len(actions))),
          flush=True)
"""


_EXECUTOR = """
from executor_exercise import start, dispatch, audit, STOPS
path, phase, seed, flag = sys.argv[1:5]
if phase == 'count':
    print(len(STOPS))
elif phase == 'dispatch':
    dispatch(path, int(sys.argv[5]))
else:
    (start if phase == 'prepare' else audit)(path, int(sys.argv[3]), sys.argv[4] == '1')
"""


_INVESTIGATION = """
from investigation_exercise import exercise
path, phase, seed, flag = sys.argv[1:5]
exercise(path, phase, int(seed), flag == '1', int(sys.argv[5]) if len(sys.argv) == 6 else None)
"""


def _integrated(work, run, seed, driver=_EXECUTOR):
    for faulted in (False, True):
        with TemporaryDirectory(dir=work) as directory:
            flag = str(int(faulted))
            run(driver, directory, "prepare", seed, flag, science=True)
            if faulted:
                count = run(driver, directory, "count", seed, flag, science=True, stdout=subprocess.PIPE)
                stops = int(count.stdout.splitlines()[-1])
                if stops != 5:
                    raise ValueError("unexpected interruption schedule")
                for index in range(stops):
                    try:
                        run(driver, directory, "dispatch", seed, flag, str(index), science=True)
                    except subprocess.CalledProcessError as error:
                        if error.returncode != 77:
                            raise
                    else:
                        raise ValueError("missed executor interruption")
            run(driver, directory, "dispatch", seed, flag, "-1" if faulted else "-2", science=True)
            run(driver, directory, "audit", seed, flag, science=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--science", action="store_true", help="also run the guarded local venv")
    parser.add_argument("-v", action="store_true")
    args = parser.parse_args()
    if not 0 <= args.seed < 2**32:
        parser.error("expected an unsigned 32-bit seed")
    with TemporaryDirectory() as directory:
        work = Path(directory).resolve()
        code = work / "code"
        code.mkdir()
        _export(code)
        env = {"HOME": str(work), "TMPDIR": str(work), "CODEX_HOME": str(work / "fake-home"),
               "XDG_CACHE_HOME": str(work / "cache"), "XDG_CONFIG_HOME": str(work / "config")}

        def run(command, *argv, science=False, **kwargs):
            python = ROOT / ".venv/bin/python" if science else sys.executable
            flags = ["-I", "-B"] + ([] if science else ["-S"])
            script = _GUARD + (_SCIENCE if science else "") + command
            return subprocess.run([python, *flags, "-c", script, *argv], cwd=code, env=env,
                                  check=True, timeout=600 if command == _TEST else 240, **kwargs)

        verbose = ["-v"] if args.v else []
        run(_TEST, *verbose)
        if args.science:
            run(_TEST, "--science", *verbose, science=True)
        seed = str(args.seed)
        plan = run("import benchmark; benchmark.main()", "--seed", seed,
                   stdout=subprocess.PIPE).stdout
        report = str(work / "demo.json")
        run("import bd; bd.main()", "demo", "--seed", seed, "--report", report,
            stdout=subprocess.DEVNULL)
        run("import bd; bd.main()", "replay", "--report", report)
        run(_CHECK, seed, input=plan)
        if args.science:
            _integrated(work, run, seed)
            _integrated(work, run, seed, _INVESTIGATION)


if __name__ == "__main__":
    main()
