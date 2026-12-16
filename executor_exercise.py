"""Assertions for committed offline exports. All paths live inside a fresh export."""
from collections import Counter
from itertools import permutations
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch

from executor import Dependencies, _open, execute, prepare
from ledger import digest

# Each stop is an actual loss of the controller process. The sealed record
# from an earlier stop must survive every subsequent interpreter restart.
STOPS = (("prepared", 0, "retry"), ("recorded", 1, "coding"),
         ("settled", 2, "tool"), ("claimed", 10, "provider"),
         ("returned", 11, "coding"))


def start(path, seed, faulted):
    root = Path(path)
    (root / "calls").mkdir()
    pin = prepare(root / "cycle", seed, adverse=faulted)
    (root / "pin").write_text(pin)


def dispatch(path, stop):
    root = Path(path)
    pin = (root / "pin").read_text()

    def checkpoint(stage, job, request):
        if stage == "claimed":
            with (root / "calls" / request["action"]).open("x") as stream:
                stream.write(job["session"])
        if stop >= 0 and (stage, job["index"], request["kind"]) == STOPS[stop]:
            os._exit(77)

    execute(root / "cycle", pin, mode="resume" if stop not in (0, -2) else "run", checkpoint=checkpoint)


def audit(path, seed, faulted):
    root = Path(path)
    pin = (root / "pin").read_text()
    reports = []
    with patch.object(subprocess, "Popen", side_effect=AssertionError("redispatch on reopen")):
        for mode in ("resume", "resume", "verify", "verify"):
            result = execute(root / "cycle", pin, mode=mode)
            reports.append(result["report"])
    if len(set(map(digest, reports))) != 1:
        raise ValueError("unstable independent replay")
    report = reports[0]
    with _open(root / "cycle", pin, Dependencies()) as (manifest, scenes, journals):
        jobs = manifest["assignments"]
        orders = {tuple(j["arm"] for j in jobs if j["block"] == block) for block in range(6)}
        if (manifest["seed"] != seed or manifest["adverse"] != faulted
                or len(set(j["session"] for j in jobs)) != 18 or orders != set(permutations("ABC"))
                or manifest["preflight"]["live_ready"] or report["live_ready"]):
            raise ValueError("bad assignment or environment")
        calls = {}
        for job, journal in zip(jobs, journals):
            if bool(journal.outcome["runtime"]) != (job["arm"] == "C"):
                raise ValueError("C runtime allocation mismatch")
            for row in journal.records:
                key = row["request"]["action"]
                if key in calls or row["stage"] not in ("settled", "claimed"):
                    raise ValueError("invalid grant")
                calls[key] = job["session"]
        if calls != {f.name: f.read_text() for f in (root / "calls").iterdir()}:
            raise ValueError("claim count or session mismatch")
    trials = report["trials"]
    errors = Counter(row["reason"] for row in trials)
    expected = ({None: 8, "pending": 7, "abstained": 1, "missing_result": 1,
                 "missing_replay": 1} if faulted else {None: 18})
    if (errors != expected or any(arm["assigned"] != 6 for arm in report["arms"].values())
            or any(pair["assigned_pairs"] != 6 for pair in report["contrasts"].values())
            or sum(t["retries"] for t in trials) != (3 if faulted else 0)):
        raise ValueError(f"incorrect executor denominators or failures {errors}")
    for row in trials:
        if row["success"]:
            dx = scenes[row["block"]][1]["dx"]
            if (row["tests"] != [False, True] or row["probes"] != [2, -2, dx]
                    or row["observed"]["cost"] != 20 + 2 * row["retries"]
                    or row["observed"]["tokens"] != 150 + 15 * row["retries"]
                    or row["verdict"]["replay_success"] is not True
                    or row["verdict"]["control_false_positives"] != 0
                    or row["verdict"]["injections"] != 20):
                raise ValueError("missing coding, provider or mission evidence")
    print(json.dumps(dict(executor_slots=len(trials), seed=seed, faulted=faulted,
                          orders=len(orders), claims=len(calls), restarts=len(STOPS) if faulted else 0,
                          reopens=2, independent_replays=2, paired=6, successes=errors[None],
                          pending=errors["pending"], missing_results=errors["missing_result"],
                          missing_replays=errors["missing_replay"], live_ready=False)), flush=True)
