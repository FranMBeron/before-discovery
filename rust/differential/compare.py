"""Fresh isolated Python vs native software checks for the generated fixtures only."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
sys.path.insert(0, str(HERE))
import oracle


def require(test, message):
    if not test:
        raise ValueError(message)


def unique(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj), "duplicate JSON key")
    return obj


def finite(number):
    value = float(number)
    require(math.isfinite(value), "non-finite number")
    return value


def decode(data):
    return json.loads(data, object_pairs_hook=unique, parse_float=finite, parse_constant=finite)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return sha256(encode(value)).hexdigest()


def invoke(command, cwd, tmp, expected=0):
    process = subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                             env=dict(PATH=os.defpath, HOME=str(tmp), TMPDIR=str(tmp)), timeout=600)
    if process.returncode != expected:
        detail = process.stderr[-1024:].decode(errors="replace")
        raise ValueError(f"{command[0]} exited {process.returncode}, expected {expected}. {detail}")
    return process.stdout


def python_cycle(source, path, seed, adverse):
    def call(phase, stop=-1):
        args = [sys.executable, "-ISB", HERE / "oracle.py", path, str(seed), str(int(adverse)), phase, str(stop)]
        return invoke(args, source, path, 77 if phase == "dispatch" and stop >= 0 else 0)

    path.mkdir()
    call("prepare")
    started = monotonic()
    if adverse:
        for i in range(len(oracle.STOPS)):
            call("dispatch", i)
    call("dispatch", -1 if adverse else -2)
    elapsed = monotonic() - started
    audit = decode(call("audit"))
    require(audit["reopens"] == audit["independent_replays"] == 2, "incomplete Python replay")
    return decode(call("collect")), elapsed


def native_cycle(path, seed, adverse):
    binary = BASE / "target" / "debug" / "bd-rust"
    root = path / "cycle"
    path.mkdir()

    def call(mode, *options, expected=0):
        return invoke([binary, mode, root, *options], BASE, path, expected)

    strategy = "survey" if seed == 101 else "partition"
    call("prepare", "--seed", "-1", expected=2)
    options = ["--seed", str(seed), "--strategy", strategy] + (["--faulted"] if adverse else [])
    pin = call("prepare", *options).decode().strip()
    require(re.fullmatch("[a-f0-9]{64}", pin), "invalid native pin")
    args = ["--pin", pin]
    call("verify", *args, expected=2)
    wrong = ("1" if pin[0] == "0" else "0") + pin[1:]
    call("run", "--pin", wrong, expected=2)
    started = monotonic()
    mode = "run"
    if adverse:
        for stop in oracle.STOPS:
            call(mode, *args, "--stop", stop, expected=77)
            mode = "resume"
    report = decode(call(mode, *args))
    elapsed = monotonic() - started
    call("run", *args, expected=2)
    restored = None
    for mode in ("verify", "resume", "resume", "verify"):
        if mode == "verify":
            trace = decode(call(mode, *args, "--deny-dispatch", "--trace"))
            if restored is not None:
                require(encode(trace) == encode(restored), "repeated verification changed the native trace")
            restored = trace
            result = trace["report"]
        else:
            result = decode(call(mode, *args, "--deny-dispatch"))
        require(encode(report) == encode(result), "native replay changed the sealed report")
    return restored, elapsed


def compare(expected, actual, path="$"):
    """Compare complete normalized trees. Integer, null and boolean types are significant."""
    if type(expected) is dict and type(actual) is dict:
        require(expected.keys() == actual.keys(), f"{path} keys differ by {expected.keys() ^ actual.keys()}")
        for key, value in expected.items():
            compare(value, actual[key], f"{path}.{key}")
        return
    if type(expected) is list and type(actual) is list:
        require(len(expected) == len(actual), f"{path} length {len(expected)} != {len(actual)}")
        for i, (left, right) in enumerate(zip(expected, actual)):
            compare(left, right, f"{path}[{i}]")
        return
    if type(expected) is float and type(actual) in (int, float):
        if math.isclose(expected, actual, abs_tol=1e-12, rel_tol=1e-12):
            return
    elif type(expected) is type(actual) and expected == actual:
        return
    raise ValueError(f"{path} Python {str(expected)[:150]} != native {str(actual)[:150]}")


def is_hash(value):
    return isinstance(value, str) and value != "0" * 64 and re.fullmatch("[0-9a-f]{64}", value)


HOST = {"memory_bytes", "wall_seconds", "cpu_seconds"}
LOGICAL = {"gpu_seconds", "tokens", "cost", "data_bytes"}


def counters(raw, limits):
    require(raw.keys() == HOST | LOGICAL, "seven counters required")
    for key, value in raw.items():
        require(type(value) in (int, float) and 0 <= value <= limits[key], f"invalid {key} reading")
    require(type(raw["memory_bytes"]) is int and raw["memory_bytes"] > 0, "missing peak RSS")
    return {k: raw[k] for k in sorted(LOGICAL)}


def records_for(slot, job, row, limits, seen):
    """Keep decisions and charges in grant order. Hash large payloads without extracting pixels."""
    normalized = []
    spent = dict.fromkeys(LOGICAL, 0)
    samples = []
    outstanding = None
    previous = None
    for i, record in enumerate(slot["records"]):
        req, receipt = record["request"], record["receipt"]
        kind, action = req["kind"], req["action"]
        require(is_hash(action) and action not in seen, "missing or reused action")
        seen.add(action)
        retry = kind == "retry"
        require(req["retry_of"] == (previous if retry else None) and (not retry or previous),
                "retry outside its claim")
        planning = kind in ("provider", "retry")
        hold = counters(req["hold"], limits)
        item = dict(kind=kind, stage=record["stage"], hold=hold, retry_of=i - 1 if retry else None,
                    request=digest(req["payload"]) if planning else req["payload"])
        if retry:
            prior = normalized[-1]
            require(prior["kind"] == "provider" and prior.get("status") == "transient"
                    and prior["request"] == item["request"], "invalid retry predecessor or context")
        if receipt is None:
            require(record["stage"] == "claimed" and i == len(slot["records"]) - 1,
                    "missing receipt without final hold")
            outstanding = {k: req[k] for k in ("kind", "action", "hold")}
        else:
            require(record["stage"] == "settled" and receipt["action"] == action, "unbound settlement")
            charge = counters(receipt["usage"], req["hold"])
            samples.append(receipt["usage"])
            for k in LOGICAL:
                spent[k] += charge[k]
            result = receipt["result"]
            if planning:
                wire = result["transport"]
                observed = wire["observed"]
                require(result["session"] == job["session"] and result["action_id"] == action
                        and wire["retry_of"] == req["retry_of"]
                        and wire["decision_sha256"] == digest(result["decision"])
                        and observed["context_sha256"] == item["request"]
                        and all(is_hash(observed[k]) for k in ("request_sha256", "cli_sha256", "policy_sha256")),
                        "unbound provider receipt")
                require((charge["data_bytes"], charge["tokens"], charge["cost"])
                        == (result["bytes"], result["tokens"], result["cost"]), "provider bill mismatch")
                item.update(status=result["status"], decision=result["decision"], usage=wire["usage"],
                            settings=observed["settings"], strategy=observed["strategy"])
            else:
                item["result"] = digest(result)
            item["charge"] = charge
        normalized.append(item)
        previous = action
    observed = counters(row["observed"], limits)
    require(spent == observed, "unreconciled logical charges")
    for key in ("wall_seconds", "cpu_seconds"):
        require(math.fsum(s[key] for s in samples) <= row["observed"][key] + 1e-9,
                f"observer undercounted {key}")
    require(max((s["memory_bytes"] for s in samples), default=0) <= row["observed"]["memory_bytes"],
            "observer undercounted memory")
    row["observed"] = observed
    reported = row["accounting"]["outstanding"]
    require(encode(reported) == encode(outstanding), "incorrect outstanding reservation")
    if reported:
        row["accounting"]["outstanding"] = dict(kind=reported["kind"], hold=normalized[-1]["hold"])
    return normalized


def normalize(trace):
    # Work on detached JSON so repeated checks cannot mutate input or share aliases.
    trace = decode(encode(trace))
    jobs, slots, report = trace["assignments"], trace["slots"], trace["report"]
    stats, rows = report["statistics"], report["trials"]
    limits = trace["limits"]
    require(limits.keys() == HOST | LOGICAL, "missing limit")
    require(len(jobs) == len(slots) == len(rows) == len(stats["trials"]) == 18,
            "incomplete denominator")
    require(len({j["session"] for j in jobs}) == 18 and is_hash(stats.pop("plan_sha256")),
            "shared session or uncommitted plan")
    seen = set()
    for i, (job, slot, row, outcome) in enumerate(zip(jobs, slots, rows, stats["trials"])):
        require(is_hash(job["session"]) and job["session"] == row.pop("session")
                and job["index"] == row["index"] == i and is_hash(row.pop("evidence")), "slot drift")
        wall = row["observed"]["wall_seconds"]
        for k in ("time_to_valid", "censored_at"):
            value = row[k]
            require(value == outcome[k], "event time drift")
            event = row["success"] if k == "time_to_valid" else not row["success"]
            if event:
                require(type(value) in (float, int) and 0 <= value <= wall
                        and (row["success"] or value == wall), "invalid event or censor time")
            else:
                require(value is None, "unexpected event or censor time")
            row[k] = outcome[k] = event
        slot["records"] = records_for(slot, job, row, limits, seen)
        del job["session"]
    return trace


def negative_checks(trace):
    """Exercise the same comparison path on independently altered results."""

    def rejects(candidate):
        try:
            compare(trace, candidate)
        except ValueError:
            return
        raise AssertionError("intentional mismatch went undetected")

    candidate = deepcopy(trace)
    candidate["assignments"][0]["arm"] = "X"
    rejects(candidate)
    candidate = deepcopy(trace)
    candidate["slots"][0]["records"][1]["request"] = "foreign-context"
    rejects(candidate)
    candidate = deepcopy(trace)
    coding = next(r for r in candidate["slots"][0]["records"] if r["kind"] == "coding")
    coding["request"]["op"] = "invalid"
    rejects(candidate)
    candidate = deepcopy(trace)
    hypotheses = next(s["memory"]["hypotheses"] for s in candidate["slots"]
                      if s["memory"] and s["memory"]["hypotheses"])
    hypotheses[0]["assessment"] = "invalid"
    rejects(candidate)
    candidate = deepcopy(trace)
    candidate["slots"][0]["records"][0]["hold"]["tokens"] += 1
    rejects(candidate)
    candidate = deepcopy(trace)
    candidate["report"]["trials"][0]["reason"] = "invalid"
    rejects(candidate)
    candidate = deepcopy(trace)
    candidate["report"]["trials"][0]["verdict"]["replay_success"] = False
    rejects(candidate)
    candidate = deepcopy(trace)
    candidate["report"]["statistics"]["contrasts"]["C-B"]["mean"] += .01
    rejects(candidate)
    candidate = deepcopy(trace)
    del candidate["slots"][-1]
    rejects(candidate)
    return 9


def invalid_traces(raw, adverse):
    """Reject corruption that could otherwise disappear during normalization."""
    def rejects(candidate):
        try:
            normalize(candidate)
        except ValueError:
            return
        raise AssertionError("invalid raw trace was accepted")

    candidate = deepcopy(raw)
    candidate["report"]["trials"][0]["evidence"] = "0" * 64
    rejects(candidate)
    for key in ("wall_seconds", "cpu_seconds", "memory_bytes"):
        candidate = deepcopy(raw)
        row = candidate["report"]["trials"][0]
        # Each forged charge remains individually below the frozen ceiling.
        candidate["slots"][0]["records"][0]["receipt"]["usage"][key] = row["observed"][key] + 1
        rejects(candidate)
    if adverse:
        candidate = deepcopy(raw)
        records = candidate["slots"][0]["records"]
        retry = next(i for i, r in enumerate(records) if r["request"]["kind"] == "retry")
        records[retry - 1]["receipt"]["result"]["status"] = "ok"
        rejects(candidate)
        candidate = deepcopy(raw)
        records = candidate["slots"][0]["records"]
        records[retry]["request"]["payload"]["turn"] += 1
        rejects(candidate)
    return 6 if adverse else 4


def reference_path(seed, adverse):
    return HERE / "references" / f"{seed}-{'faulted' if adverse else 'normal'}.jsonl"


def lines(trace):
    """One manifest and report header, followed by each normalized assignment and trial."""
    report = trace["report"]
    header = dict(oracle=oracle.REVISION, inventory=oracle.INVENTORY, limits=trace["limits"],
                  report={k: v for k, v in report.items() if k != "trials"})
    yield header
    for job, slot, row in zip(trace["assignments"], trace["slots"], report["trials"]):
        yield dict(job=job, slot=slot, trial=row)


def reference(seed, adverse):
    rows = [decode(line) for line in reference_path(seed, adverse).read_bytes().splitlines()]
    header, *trials = rows
    require(header["oracle"] == oracle.REVISION and header["inventory"] == oracle.INVENTORY
            and len(trials) == 18, "invalid oracle reference")
    return dict(limits=header["limits"], report=dict(header["report"], trials=[r["trial"] for r in trials]),
                assignments=[r["job"] for r in trials], slots=[r["slot"] for r in trials])


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--seed", type=int, choices=(101, 202))
    parser.add_argument("--python-only", action="store_true", help="regenerate and check just Python")
    args = parser.parse_args()
    binary = BASE / "target" / "debug" / "bd-rust"
    if not args.python_only and not binary.is_file():
        parser.error("BLOCKED: build bd-rust first with cargo build --offline")
    compared = checked = 0
    with TemporaryDirectory() as tmp:
        source = Path(tmp) / "oracle"
        oracle.export(BASE, source)
        for seed in ([args.seed] if args.seed else [101, 202]):
            for adverse in (False, True):
                case = f"{seed}-{'faulted' if adverse else 'normal'}"
                raw, elapsed = python_cycle(source, Path(tmp) / ("python-" + case), seed, adverse)
                expected = normalize(raw)
                compare(reference(seed, adverse), expected, "pinned_reference")
                checked += len(expected["slots"])
                result = dict(case=case, oracle=oracle.REVISION, python_seconds=round(elapsed, 3),
                              python_claims=sum(len(s["records"]) for s in expected["slots"]),
                              python_slots=len(expected["slots"]), normalized_sha256=digest(expected),
                              rejected_invalid_traces=invalid_traces(raw, adverse),
                              rejected_mutations=negative_checks(expected), python_reopens=2, python_verifies=2,
                              python_forced_exits=len(oracle.STOPS) if adverse else 0, parity="BLOCKED")
                if not args.python_only:
                    native, duration = native_cycle(Path(tmp) / ("rust-" + case), seed, adverse)
                    compare(expected, normalize(native), case)
                    compared += len(native["slots"])
                    result.update(native_seconds=round(duration, 3), native_reopens=2, native_verifies=2,
                                  native_forced_exits=len(oracle.STOPS) if adverse else 0,
                                  compared_slots=len(native["slots"]), parity="PASS")
                print(json.dumps(result, sort_keys=True), flush=True)
    status = "BLOCKED" if args.python_only else "PASS" if compared == 72 else "PARTIAL"
    print(json.dumps(dict(python_slots=checked, compared_slots=compared, equivalence=status)))


if __name__ == "__main__":
    main()
