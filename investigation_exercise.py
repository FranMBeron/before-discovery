"""Independent checks for clean exports of the open investigation path."""
from collections import Counter
from itertools import permutations
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import executor
from executor_exercise import STOPS
from executor_resources import total
import investigation
from ledger import digest
import project
import synthetic_fields
import transport


def _guard(event, args):
    if event in ("os.system", "os.exec", "os.posix_spawn"):
        raise AssertionError("direct launch forbidden")
    if event == "subprocess.Popen" and not (
            project.trusted_child(*args) or transport.trusted_child(*args)):
        raise AssertionError("unknown fixture child")


def _check_trial(job, journal, trial, calls):
    if (bool(journal.outcome["runtime"]) != (job["arm"] == "C")
            or trial["session"] != job["session"] or trial["interventions"] != 0):
        raise ValueError("misallocated runtime, session or assisted trial")
    usage = [journal.outcome["overhead"]]
    records = journal.records
    for row in records:
        request = row["request"]
        key, kind = request["action"], request["kind"]
        if key in calls or row["stage"] not in ("settled", "claimed"):
            raise ValueError("duplicate or unfinished grant")
        calls[key] = job["session"]
        if kind in ("provider", "retry"):
            context = request["payload"]
            if (("memory" in context) != (job["arm"] == "C")
                    or ("stack" in context["operations"]) != job["tools"]
                    or context["field"]["input_sha256"] != job["input_sha256"]):
                raise ValueError("unexpected participant view")
        if kind == "tool":
            payload = request["payload"]
            if (payload["op"] == "stack" and not job["tools"]
                    or ("plan" in payload) != (job["arm"] == "C")):
                raise ValueError("unauthorized tool or plan")
            if row["stage"] == "settled":
                observation = row["receipt"]["result"]
                if (("pixels" in observation) != (payload["op"] == "raw")
                        or ("samples" in observation) != (payload["op"] == "stack")):
                    raise ValueError("raw route received a computed measurement")
        if row["stage"] == "claimed":
            if not trial["pending"] or row["receipt"] is not None:
                raise ValueError("lost claim was treated as settled")
        else:
            usage.append(row["receipt"]["usage"])
    if (total(usage) != trial["observed"] or trial["actions"] != len(records)
            or trial["pending"] != (records[-1]["stage"] == "claimed")):
        raise ValueError("unreconciled charge or claim")
    if trial["success"]:
        verdict = trial["verdict"]
        if (not verdict["replay_success"] or verdict["control_false_positives"]
                or not verdict["injections"] or not trial["measurements"]
                or trial["tests"] != [False, True]):
            raise ValueError("missing independently verified exercise evidence")


def _audit(path, pin, seed, faulted, deps):
    reports = []
    with patch.object(subprocess, "Popen", side_effect=AssertionError("redispatch")), \
            patch.object(transport.Fixture, "turn", side_effect=AssertionError("provider invoked")), \
            patch.object(synthetic_fields, "windows", side_effect=AssertionError("raw worker invoked")), \
            patch.object(synthetic_fields, "observe", side_effect=AssertionError("tool invoked")), \
            patch.object(project, "perform", side_effect=AssertionError("project invoked")):
        for mode in ("verify", "resume", "resume", "verify"):
            reports.append(investigation.execute(path / "cycle", pin, mode=mode, deps=deps)["report"])
    if len(set(map(digest, reports))) != 1:
        raise ValueError("reopen altered the report")
    report = reports[0]
    stats, trials = report["statistics"], report["trials"]
    calls = {}
    with executor._open(path / "cycle", pin, deps) as (manifest, scenes, journals):
        jobs = manifest["assignments"]
        orders = {tuple(j["arm"] for j in jobs if j["block"] == block) for block in range(6)}
        if (manifest["schema"] != "offline-investigation.v1" or manifest["adverse"] != faulted
                or manifest["seed"] != seed or len(trials) != 18 or orders != set(permutations("ABC"))
                or len({job["session"] for job in jobs}) != 18 or report["live_ready"]
                or manifest["deployment"]["live_ready"] or manifest["deployment"]["checked"] != 18
                or not manifest["deployment"]["evaluator_checked"]
                or stats["plan_sha256"] != digest(manifest["preregistration"])):
            raise ValueError("investigation freeze, isolation or assignment mismatch")
        for job, journal, trial in zip(jobs, journals, trials):
            _check_trial(job, journal, trial, calls)
        answers = {j.outcome["submission"]["value"] for j, row in zip(journals, trials)
                   if row["success"]}
        outstanding = {job["index"]: j.records[-1]["request"]["kind"]
                       for job, j in zip(jobs, journals) if j.outcome["status"] == "pending"}
        expected_claims = {i: "provider" for i in (4, 5, 6, 7, 10, 12)} if faulted else {}
        if faulted:
            expected_claims[11] = "coding"
        if outstanding != expected_claims:
            raise ValueError(f"unexpected unresolved claims {outstanding}")
    if calls != {f.name: f.read_text() for f in (path / "calls").iterdir()}:
        raise ValueError("claim audit does not match dispatch history")
    counts = Counter(t["reason"] for t in trials)
    retries = sum(t["retries"] for t in trials)
    expected = (dict(pending=7, abstained=1, missing_result=1, missing_replay=1)
                if faulted else {})
    # Keep legitimate scoring failures in the denominator on arbitrary seeds.
    incidents = {k: v for k, v in counts.items() if k not in (None, "failed_checks")}
    if (incidents != expected or retries != (3 if faulted else 0)
            or stats["contrasts"]["C-B"]["role"] != "primary" or not stats["pilot_only"]
            or any(c["assigned_pairs"] != 6 for c in stats["contrasts"].values())
            or any(summary["assigned"] != 6 for summary in stats["arms"].values())
            or [r["success"] for r in stats["trials"]] != [r["success"] for r in trials]):
        raise ValueError(f"assignment or fault mismatch {counts}")
    lengths = sorted({t["steps"] for t in trials if t["success"]})
    novel = sorted(answers - {None, -4, 0, 4})
    if seed in (101, 202) and (counts["failed_checks"] or not novel
                               or not faulted and len(lengths) < 2):
        raise ValueError(f"held-out fixture regression {counts}, {novel}, {lengths}")
    print(json.dumps(dict(investigation_slots=len(trials), seed=seed, faulted=faulted,
                          strategy=deps.provider.strategy, orders=len(orders), claims=len(calls),
                          restarts=len(STOPS) if faulted else 0, retries=retries, successes=counts[None],
                          pending=counts["pending"], failed_checks=counts["failed_checks"],
                          missing_results=counts["missing_result"], missing_replays=counts["missing_replay"],
                          abstained=counts["abstained"], verified_steps=lengths, novel_answers=novel,
                          reopens=2, independent_replays=2, paired=6, live_ready=False)), flush=True)


def exercise(path, phase, seed, faulted, stop=None):
    """The external test driver chooses a double before freeze, never during a trial."""
    sys.addaudithook(_guard)
    path = Path(path)
    fixture = transport.Fixture("survey" if seed % 2 else "partition")
    deps = investigation.Dependencies(provider=fixture)
    if phase == "count":
        print(len(STOPS))
        return
    if phase == "prepare":
        (path / "calls").mkdir()
        pin = investigation.prepare(path / "cycle", seed, adverse=faulted, deps=deps)
        (path / "pin").write_text(pin)
        return
    pin = (path / "pin").read_text()
    if phase == "audit":
        return _audit(path, pin, seed, faulted, deps)
    if phase != "dispatch":
        raise ValueError("unknown phase")

    def checkpoint(stage, job, request):
        if stage == "claimed":
            with (path / "calls" / request["action"]).open("x") as stream:
                stream.write(job["session"])
        if stop >= 0 and (stage, job["index"], request["kind"]) == STOPS[stop]:
            os._exit(77)

    mode = "run" if stop in (-2, 0) else "resume"
    investigation.execute(path / "cycle", pin, mode=mode, checkpoint=checkpoint, deps=deps)
