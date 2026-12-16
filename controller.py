"""Measured, serial offline checks over trusted arithmetic and image fixtures.

Temporary copies and distinct interpreters reduce accidental state sharing.
The children run as the same user, with no filesystem or network sandbox.
There is no entry point for participant code, live providers or real inputs.
"""
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
from secrets import token_hex
import selectors
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from uuid import uuid4

from benchmark import preview, validate_preview
from evaluator import _evidence_valid, aggregate, freeze, score
from ledger import digest, file_digest
from observer import Observer


_BASE = ("fixture_worker.py", "ledger.py", "mock_provider.py")
_TOOLS = ("fixture_tools.py", "tool_registry.py")
_RUNTIME = tuple("harness/" + name + ".py" for name in (
    "__init__", "budget", "checkpoint", "domain", "jsonutil", "memory", "planning", "runtime"))
_ROUTES = {"A": "raw", "B": "tools", "C": "runtime"}
_PRIVATE = ("home", "scratch", "cache", "conversation")
_MAX_OUTPUT = 4096


def _files(arm, sky):
    names = _BASE + (("sky_worker.py",) if sky else ())
    if arm in ("B", "C"):
        names += ("synthetic_sky.py", "tool_registry.py") if sky else _TOOLS
    if arm == "C":
        names += _RUNTIME + (("sky_task.py",) if sky else ())
    return names


def _sources(sky=False):
    """Freeze one trusted source image before any trial starts."""
    base = Path(__file__).resolve().parent
    files = {}
    for name in _files("C", sky):
        path = base / name
        if path.resolve() != path or not path.is_file():
            raise ValueError("expected regular fixture sources")
        files[name] = path.read_bytes()
    return files


def _stage(root, files, *, allocated=False):
    expected = {"home", "cache", "scratch"} if allocated else set()
    if (root.is_symlink() or {p.name for p in root.iterdir()} != expected
            or any(p.is_symlink() or not p.is_dir() or any(p.iterdir()) for p in root.iterdir())):
        raise ValueError("expected empty private allocation before staging")
    for directory in (("conversation",) if allocated else _PRIVATE):
        (root / directory).mkdir(mode=0o700)
    for name, data in files.items():
        path = root / "code" / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)
        path.chmod(0o400)


def _check_workspace(root, files, checkpoint=False, *, states=()):
    """Reject unexpected state, including changed source and symlink substitutions."""
    directories = {Path(name) for name in _PRIVATE} | {Path("code")}
    staged = {Path("code") / name: data for name, data in files.items()}
    directories.update(path.parent for path in staged)
    allowed = directories | staged.keys()
    for generation in states:
        allowed.update(Path(f"scratch/state-{generation}.json" + suffix) for suffix in ("", ".ledger"))
    if checkpoint:
        allowed.update((Path("scratch/state.json"), Path("scratch/state.json.ledger")))
    if (root.is_symlink() or root.stat().st_mode & 0o7777 != 0o700
            or {p.relative_to(root) for p in root.rglob("*")} != allowed):
        raise ValueError("unexpected workspace contents")
    for name in allowed:
        path = root / name
        if path.is_symlink() or (not path.is_dir() if name in directories
                                 else not path.is_file() or path.stat().st_nlink != 1):
            raise ValueError("invalid workspace entry")
        if path.stat().st_uid != os.getuid() or (name in directories and path.stat().st_mode & 0o7777 != 0o700):
            raise ValueError("shared workspace or invalid owner")
        if name in staged and (path.stat().st_mode & 0o7777 != 0o400
                               or path.stat().st_size != len(staged[name])
                               or path.read_bytes() != staged[name]):
            raise ValueError("changed worker source")


def _kill_group(child):
    # start_new_session gives this worker a private process group.
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError:
        # Darwin can report EPERM after exit. Do not skip reaping or pipe
        # cleanup. Send to the child directly if it has not yet been reaped.
        if child.returncode is None:
            try:
                os.kill(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def _collect(child, deadline, cancel=None):
    """Bound stdout while reading. Reap exactly this PID for independent CPU usage."""
    output = bytearray()
    status = "timeout"
    with selectors.DefaultSelector() as selector:
        selector.register(child.stdout, selectors.EVENT_READ)
        while time.monotonic() < deadline:
            if cancel is not None and cancel():
                status = "interrupted"
                break
            if not selector.get_map():
                # EOF can precede termination. Keep the same deadline through exit.
                pid, result, usage = os.wait4(child.pid, os.WNOHANG)
                if pid:
                    child.returncode = os.waitstatus_to_exitcode(result)
                    return ("crash" if child.returncode else "ok"), bytes(output), usage
                time.sleep(0.001)
                continue
            left = max(0, deadline - time.monotonic())
            if selector.select(min(left, 0.05) if cancel is not None else left):
                chunk = os.read(child.stdout.fileno(), _MAX_OUTPUT + 1 - len(output))
                if not chunk:
                    selector.unregister(child.stdout)
                output.extend(chunk)
                if len(output) > _MAX_OUTPUT:
                    status = "rejected"
                    break
    _kill_group(child)
    _, result, usage = os.wait4(child.pid, 0)
    child.returncode = os.waitstatus_to_exitcode(result)
    return status, b"", usage


class _NotStarted(OSError):
    """No child was created, so there is no worker CPU or provider attempt."""


class _Cancelled(_NotStarted):
    """The caller cancelled before process creation."""


def _launch(root, request, deadline, *, cancel=None):
    env = {"HOME": str(root / "home"), "TMPDIR": str(root / "scratch"),
           "XDG_CACHE_HOME": str(root / "cache")}
    command = [str(Path(sys.executable).resolve()), "-I", "-S", "-B", "code/fixture_worker.py"]
    # Hand off an already-open read-only descriptor with no remaining pathname.
    path = root / "request.json"
    try:
        with path.open("xb") as stream:
            stream.write(json.dumps(request, allow_nan=False).encode())
        source = path.open("rb")
    except OSError as exc:
        raise _NotStarted from exc
    with source:
        try:
            path.unlink()
            if cancel is not None and cancel():
                raise _Cancelled
            if time.monotonic() >= deadline:
                raise _NotStarted
            process = subprocess.Popen(command, cwd=root, env=env, stdin=source,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                       close_fds=True, start_new_session=True)
        except _Cancelled:
            raise
        except OSError as exc:
            raise _NotStarted from exc
        with process as child:
            try:
                status, output, usage = _collect(child, deadline, cancel)
            finally:
                _kill_group(child)
            return status, output, usage.ru_utime + usage.ru_stime


def _check_calls(calls, request, duration):
    sky = request.get("task") == "sky-pair.v1"
    parameters = [{"dx": 6}, {"dx": 0}] if sky else [{"index": 0}]
    if type(calls) is not list or len(calls) != 2 * len(parameters):
        raise ValueError("incomplete worker trace")
    binding = digest(request)
    previous = 0
    for i, row in enumerate(calls):
        kind = "provider" if i % 2 == 0 else ("coding" if request["route"] == "raw" else "tool")
        args = parameters[i // 2]
        if type(row) is not dict or not _seconds(row.get("elapsed")) or not previous <= row["elapsed"] <= duration:
            raise ValueError("invalid worker timing")
        action = digest([binding, i, kind, args])
        expected = dict(action=action, kind=kind, parameters=args, tokens=2 if i % 2 == 0 else 0,
                        elapsed=row["elapsed"])
        if digest(row) != digest(expected):
            raise ValueError("inconsistent worker action receipt")
        previous = row["elapsed"]


def _receipt(output, request_hash, request, root):
    if type(output) is not bytes or not 0 < len(output) <= _MAX_OUTPUT:
        raise ValueError("missing or oversized worker output")
    packet = json.loads(output)
    sky = request.get("task") == "sky-pair.v1"
    fields = {"request_sha256", "simulated_tokens", "report", "state_sha256", "calls"}
    if sky:
        fields.add("measurements")
    if (type(packet) is not dict or packet.keys() != fields
            or json.dumps(packet, sort_keys=True, allow_nan=False).encode() != output
            or packet["request_sha256"] != request_hash
            or type(packet["simulated_tokens"]) is not int or packet["simulated_tokens"] != (4 if sky else 2)
            or not _evidence_valid(packet["report"])):
        raise ValueError("invalid worker receipt")
    if sky:
        from sky_check import validate_measurements
        validate_measurements(request["inputs"], packet)
    if request["route"] == "runtime":
        # Read back the closed checkpoint for this exact session. No dispatch.
        state = root / "scratch/state.json"
        if not 0 < state.stat().st_size <= 65536 or packet["state_sha256"] != file_digest(state):
            raise ValueError("changed checkpoint")
        if sky:
            from sky_check import verify_checkpoint
            verify_checkpoint(state, request, packet)
            return packet
        from fixture_tools import SyntheticTools
        from harness.planning import Policy
        from harness.runtime import Runtime
        ceiling = request["limits"]["tokens"]
        replay = Runtime(state, request["session"], request["protocol_sha256"],
                         SyntheticTools(request["inputs"]), ceiling, Policy(1, 512, 2), resume=True)
        expected = dict(name="pair_sum.v1", arguments=dict(input_sha256=request["input_sha256"], index=0),
                        prediction=0, stop="always", max_tokens=1, refs=[])
        history = replay.records
        if ([row["used"] for row in history] != [2, 0]
                or digest(history[1]["proposal"]) != digest(expected)):
            raise ValueError("checkpoint differs from scripted action or usage")
        if (replay.status != "complete" or replay.remaining != ceiling - packet["simulated_tokens"]
                or digest(replay.result) != packet["report"]["evidence_sha256"]):
            raise ValueError("worker report differs from checkpoint")
    elif packet["state_sha256"] is not None:
        raise ValueError("unexpected checkpoint")
    return packet


def _trial(job, request, image, *, cancel=None):
    start = time.monotonic()
    cpu = time.thread_time()
    limits = request["limits"]
    observer = Observer(limits)
    deadline = start + limits["wall_seconds"]
    arm = job["arm"]
    if (arm not in _ROUTES or request["route"] != _ROUTES[arm] or job["tools"] is not (arm in "BC")
            or job["harness"] is not (arm == "C")):
        raise ValueError("inconsistent dispatch")
    if "task" in request and request["task"] != "sky-pair.v1":
        raise ValueError("unknown fixture")
    sky = "task" in request
    names = _files(arm, sky)
    minimum = (4 if sky else 2) + int(arm == "C")
    files = {name: image[name] for name in names}
    # No child cost before dispatch. A lost measurement after dispatch is unknown.
    worker_cpu = 0.0
    dispatched = False
    packet = {}
    submitted = None
    setup = None
    try:
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            _stage(root, files)
            _check_workspace(root, files)
            if cancel is not None and cancel():
                raise _Cancelled
            if time.monotonic() >= deadline:
                status = "timeout"
            # C must hold one extra token for the tool, then releases it
            # unused. All arms share the same ceiling and simulated charge.
            elif (limits["tokens"] < minimum
                  or time.thread_time() - cpu >= limits["cpu_seconds"]):
                status = "budget_exhausted"
            else:
                request_hash = digest(request)
                worker_cpu = None
                dispatched = True
                setup = time.monotonic() - start
                options = {} if cancel is None else {"cancel": cancel}
                status, output, worker_cpu = _launch(root, request, deadline, **options)
                # Seal the participant interval before controller-side validation,
                # checkpoint reconstruction, workspace inspection and teardown.
                submitted = time.monotonic(), time.thread_time()
                if (type(worker_cpu) not in (int, float) or worker_cpu < 0
                        or worker_cpu > sys.float_info.max or not math.isfinite(worker_cpu)):
                    worker_cpu = None
                    raise ValueError("invalid worker CPU measurement")
                if status == "ok":
                    _check_workspace(root, files, checkpoint=arm == "C")
                    candidate = _receipt(output, request_hash, request, root)
                    _check_calls(candidate["calls"], request, submitted[0] - start - setup)
                    if arm == "C" and file_digest(root / "scratch/state.json") != candidate["state_sha256"]:
                        raise ValueError("checkpoint changed on readback")
                    packet = candidate
    except (ValueError, RecursionError):
        status = "rejected"
    except _Cancelled:
        dispatched, worker_cpu, status = False, 0.0, "interrupted"
    except _NotStarted:
        dispatched, worker_cpu, status = False, 0.0, "crash"
    except OSError:
        status = "crash"
    end = time.monotonic(), time.thread_time()
    cutoff = submitted or end
    elapsed = cutoff[0] - start
    controller_cpu = cutoff[1] - cpu
    verification = dict(wall_seconds=end[0] - cutoff[0], cpu_seconds=end[1] - cutoff[1])
    total_cpu = None if worker_cpu is None else worker_cpu + controller_cpu
    if elapsed > limits["wall_seconds"]:
        status = "timeout"
    elif total_cpu is not None and total_cpu > limits["cpu_seconds"]:
        status = "budget_exhausted"
    row = {
        "workspace": job["workspace"], "block": job["block"], "arm": arm,
        "session": request["session"], "input_sha256": request["input_sha256"],
        "dispatched": dispatched, "request_sha256": digest(request),
        "start": start, "deadline": deadline, "verification": verification,
        "calls": packet.get("calls", []), "setup_seconds": setup if dispatched else elapsed,
        "terminal_cause": "submitted" if status == "ok" else status,
        "receipt_sha256": digest([job["workspace"], packet]) if packet else None,
        "status": status, "wall_seconds": elapsed, "worker_cpu_seconds": worker_cpu,
        "controller_cpu_seconds": controller_cpu, "simulated_tokens": packet.get("simulated_tokens"),
        "report": packet.get("report"), "state_sha256": packet.get("state_sha256"),
    }
    if sky:
        row["measurements"] = packet.get("measurements")
    return row, _observe(observer, row)


def _observe(observer, row):
    # Each returned attempt gets its own event. A lost packet only proves a
    # process started. It cannot establish provider usage or a tool success.
    worker = row["worker_cpu_seconds"]
    total = None if worker is None else worker + row["controller_cpu_seconds"]
    observer.record("setup", row["setup_seconds"], usage={"cpu_seconds": 0})
    for call in row["calls"]:
        observer.record(call["kind"], row["setup_seconds"] + call["elapsed"], usage={"cpu_seconds": 0})
    if row["dispatched"] and not row["calls"]:
        observer.record("process", row["wall_seconds"], usage={"cpu_seconds": None if worker is None else 0},
                        status=row["status"])
    observer.record("orchestration", row["wall_seconds"], usage={"cpu_seconds": total},
                    status=row["status"] if not row["dispatched"] or row["calls"] else "ok")
    observer.record("finish", row["wall_seconds"], status=row["status"])
    return observer.summary()


def _fixture(seed):
    plan = preview(seed)
    validate_preview(plan)
    image = _sources()
    source_hash = digest({name: sha256(data).hexdigest() for name, data in image.items()})
    shared = plan["shared"]
    values = bytes.fromhex(digest(["arithmetic-input-v1", seed]))
    inputs = {"samples": list(values[:3]), "controls": [values[3], -values[3], values[4]]}
    input_hash = digest(inputs)
    brief = "Sum the first pair of samples and the first pair of controls."
    protocol_hash = digest([plan["shared_sha256"], brief, input_hash, source_hash])
    # Independent arithmetic on the original arrays, outside participant processes.
    truth = {"value": inputs["samples"][0] + inputs["samples"][1],
             "control": inputs["controls"][0] + inputs["controls"][1]}
    rules = freeze(shared["task"], truth["value"], truth["control"])
    replay = dict(truth, evidence_sha256=digest(truth))
    common = dict(protocol_sha256=protocol_hash, limits=shared["limits"], brief=brief,
                  inputs=inputs, input_sha256=input_hash)
    header = dict(mode="measured-synthetic-check", live_ready=False, plan_sha256=digest(plan),
                  input_sha256=input_hash, source_sha256=source_hash, protocol_sha256=protocol_hash)
    return plan, image, common, header, rules, replay


def _sky_fixture(seed, injected):
    if type(injected) is not bool:
        raise ValueError("expected a synthetic fixture switch")
    plan = preview(seed)
    validate_preview(plan)
    from synthetic_sky import make_scene
    from sky_check import decisions, reference

    image = _sources(sky=True)
    source_hash = digest({name: sha256(data).hexdigest() for name, data in image.items()})
    inputs = make_scene(seed, size=25, frames=5, flux=60., injected=injected)
    input_hash = digest(inputs)
    brief = "Measure ADU flux and uncertainty at dx=6 then dx=0, dy=0. Flag S/N >= 15."
    protocol = digest(["sky-pair.v1", plan["shared_sha256"], brief, input_hash, source_hash])
    common = dict(task="sky-pair.v1", protocol_sha256=protocol, limits=plan["shared"]["limits"],
                  brief=brief, inputs=inputs, input_sha256=input_hash)
    header = dict(mode="measured-sky-check", live_ready=False, plan_sha256=digest(plan),
                  input_sha256=input_hash, source_sha256=source_hash, protocol_sha256=protocol)
    # The integer labels never enter the request. The expected decision and
    # the independently recomputed decision are separate evaluator inputs.
    return plan, image, common, header, freeze("sky-pair.v1", int(injected), 0), decisions(reference(inputs))


def measured_cycle(seed=42):
    """Run only the 18 generated assignments. Return telemetry and blinded scores."""
    return _measure(_fixture, seed)


def measured_sky_cycle(seed=42, *, injected=True):
    """Fixed nominal and displaced aperture check, never a scientific search."""
    return _measure(_sky_fixture, seed, injected)


def _measure(fixture, *args):
    start = time.monotonic()
    cpu = time.thread_time()
    plan, image, common, header, rules, replay = fixture(*args)
    cycle_nonce = digest([token_hex(32), uuid4().hex])
    prep = {"wall_seconds": time.monotonic() - start, "cpu_seconds": time.thread_time() - cpu}
    rows = []
    scores = {}
    for job in plan["assignments"]:
        session = digest([cycle_nonce, job["workspace"]])
        request = dict(common, session=session, route=_ROUTES[job["arm"]])
        row, observation = _trial(job, request, image)
        rows.append(row)
        scores[job["workspace"]] = score(rules, row["report"], observation, replay)
    return dict(header, cycle_nonce=cycle_nonce, preparation=prep, preparation_sha256=digest(prep),
                rows=rows, rows_sha256=digest(rows),
                summary=aggregate(plan["assignments"], scores))


def _hash(value):
    return (type(value) is str and re.fullmatch("[0-9a-f]{64}", value)
            and int(value, 16) != 0)


def _seconds(value):
    return type(value) in (float, int) and 0 <= value <= sys.float_info.max


def _verify_row(row, job, common):
    sky = common.get("task") == "sky-pair.v1"
    fields = {
            "workspace", "block", "arm", "session", "input_sha256", "request_sha256", "dispatched",
            "status", "wall_seconds", "worker_cpu_seconds", "controller_cpu_seconds",
            "start", "deadline", "verification", "terminal_cause", "calls", "setup_seconds",
            "simulated_tokens", "report", "state_sha256", "receipt_sha256"}
    if sky:
        fields.add("measurements")
    if type(row) is not dict or row.keys() != fields:
        raise ValueError("unexpected telemetry fields")
    for name in ("workspace", "block", "arm"):
        if type(row[name]) is not type(job[name]) or row[name] != job[name]:
            raise ValueError("unexpected assignment")
    request = dict(common, session=row["session"], route=_ROUTES[job["arm"]])
    if (not _hash(row["session"]) or row["request_sha256"] != digest(request)
            or row["input_sha256"] != common["input_sha256"]):
        raise ValueError("invalid session binding")
    dispatched = row["dispatched"]
    worker = row["worker_cpu_seconds"]
    status = row["status"]
    verification = row["verification"]
    if (not _seconds(row["start"]) or not _seconds(row["deadline"])
            or row["deadline"] != row["start"] + common["limits"]["wall_seconds"]
            or row["terminal_cause"] != ("submitted" if status == "ok" else status)
            or type(verification) is not dict or verification.keys() != {"wall_seconds", "cpu_seconds"}
            or not all(_seconds(v) for v in verification.values())):
        raise ValueError("inconsistent clock or terminal cause")
    if (type(dispatched) is not bool or not _seconds(row["controller_cpu_seconds"])
            or not _seconds(row["wall_seconds"]) or row["wall_seconds"] == 0
            or (worker is not None and not _seconds(worker))
            or (not dispatched and worker != 0)
            or not _seconds(row["setup_seconds"]) or row["setup_seconds"] > row["wall_seconds"]
            or (not dispatched and row["setup_seconds"] != row["wall_seconds"])
            or status not in ("ok", "timeout", "crash", "budget_exhausted", "rejected", "interrupted")):
        raise ValueError("invalid measured event")
    if row["report"] is None:
        if (row["calls"] != [] or status == "ok" or row["state_sha256"] is not None or row["simulated_tokens"] is not None
                or row.get("measurements") is not None or row["receipt_sha256"] is not None):
            raise ValueError("unexpected empty receipt")
    elif (not dispatched or worker is None or not _evidence_valid(row["report"])
          or type(row["simulated_tokens"]) is not int or row["simulated_tokens"] != (4 if sky else 2)
          or (not _hash(row["state_sha256"]) if job["harness"] else row["state_sha256"] is not None)):
        raise ValueError("invalid measured receipt")
    elif sky:
        from sky_check import validate_measurements
        validate_measurements(common["inputs"], row)
    if row["report"] is not None:
        _check_calls(row["calls"], request, row["wall_seconds"] - row["setup_seconds"])
        packet = {k: row[k] for k in ("request_sha256", "simulated_tokens", "report", "state_sha256", "calls")}
        if sky:
            packet["measurements"] = row["measurements"]
        if row["receipt_sha256"] != digest([job["workspace"], packet]):
            raise ValueError("worker receipt does not belong to this slot")
    observation = _observe(Observer(common["limits"]), row)
    exceeded = observation["exceeded"]
    if "wall_seconds" in exceeded:
        if status != "timeout":
            raise ValueError("wall timeout not recorded")
    elif "cpu_seconds" in exceeded:
        if status != "budget_exhausted":
            raise ValueError("CPU overrun not recorded")
    elif (status == "budget_exhausted"
          and (dispatched or common["limits"]["tokens"] >= (4 if sky else 2) + int(job["harness"]))
          and (observation["metrics"]["cpu_seconds"] is None
               or observation["metrics"]["cpu_seconds"] < common["limits"]["cpu_seconds"])):
        raise ValueError("unsubstantiated budget exhaustion")
    elif status == "timeout" and not dispatched and row["wall_seconds"] < common["limits"]["wall_seconds"]:
        raise ValueError("unsubstantiated pre-launch timeout")
    elif row["report"] is not None and status not in ("ok", "crash"):
        # Temporary workspace cleanup can fail after receipt validation.
        raise ValueError("unexpected report for a failed worker")
    return observation


def verify_measured(snapshot, seed=42):
    """Recompute scores from trusted saved rows without launching workers.

    State hashes record the controller's original readback. Temporary files
    no longer exist. These unsigned hashes cannot prove execution or prevent
    a coordinated rewrite of the measurements and their commitments.
    """
    _verify(snapshot, _fixture(seed))


def verify_measured_sky(snapshot, seed=42, *, injected=True):
    """Reconstruct the generated input and score without invoking participants."""
    _verify(snapshot, _sky_fixture(seed, injected))


def _verify(snapshot, fixture):
    plan, _, common, header, rules, replay = fixture
    try:
        if (type(snapshot) is not dict
                or json.loads(json.dumps(snapshot, allow_nan=False)) != snapshot):
            raise ValueError("expected a JSON snapshot")
        prep = snapshot["preparation"]
        nonce = snapshot["cycle_nonce"]
        if not _hash(nonce):
            raise ValueError("invalid cycle nonce")
        if (type(prep) is not dict or prep.keys() != {"wall_seconds", "cpu_seconds"}
                or not all(_seconds(v) for v in prep.values())):
            raise ValueError("invalid shared preparation")
        rows = snapshot["rows"]
        jobs = plan["assignments"]
        if type(rows) is not list or len(rows) != len(jobs):
            raise ValueError("missing assigned worker rows")
        scores = {}
        sessions = set()
        states = set()
        prior_end = 0
        for job, row in zip(jobs, rows):
            observation = _verify_row(row, job, common)
            if row["start"] < prior_end:
                raise ValueError("overlapping serial assignments")
            prior_end = row["start"] + row["wall_seconds"] + row["verification"]["wall_seconds"]
            if row["session"] in sessions or row["session"] != digest([nonce, job["workspace"]]):
                raise ValueError("session does not match assignment")
            sessions.add(row["session"])
            if row["state_sha256"] is not None:
                if row["state_sha256"] in states:
                    raise ValueError("checkpoint reused across sessions")
                states.add(row["state_sha256"])
            scores[job["workspace"]] = score(rules, row["report"], observation, replay)
        expected = dict(header, cycle_nonce=nonce, preparation=prep, preparation_sha256=digest(prep),
                        rows=rows, rows_sha256=digest(rows),
                        summary=aggregate(jobs, scores))
        if digest(expected) != digest(snapshot):
            raise ValueError("inconsistent measured snapshot")
    except (TypeError, KeyError, OverflowError, RecursionError) as exc:
        raise ValueError("invalid measured snapshot") from exc
