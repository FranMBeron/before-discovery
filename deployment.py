"""Render and rehearse a Linux isolation plan entirely as offline data.

Only the external controller sees this document. There is no executable, image
reference, command, credential, host inspection or launch interface. The image
digests identify invented inventories, never real images. Even a matching
external commitment to every simulated observation cannot enable live use.
"""
from copy import deepcopy
from itertools import permutations
import json

import executor_resources as meter
from harness.jsonutil import check_json
from ledger import digest
from observer import exact
from preflight import _fields, _hash, _identifier
from transport import Fixture, validate_identity


# Mirror the existing offline science environment. A future Linux build still
# needs an independent wheel lock (including hashes) and signed image digests.
_PINS = {"python": "3.9.6", "astropy": "6.0.1",
         "astropy-iers-data": "0.2026.3.16.0.53.33", "numpy": "1.26.4",
         "packaging": "26.3", "pyerfa": "2.0.1.5", "PyYAML": "6.0.3"}
_PRIVATE = {"root": "/work", "home": "/home/worker", "scratch": "/tmp", "cache": "/cache"}
_NAMESPACES = ("user", "pid", "mnt", "net", "ipc", "uts", "cgroup")
_PROBES = ("checkout", "history", "labels", "other_trials", "input_write",
           "network", "gpu", "privilege_escalation", "controller", "host_paths")
_NETWORK = dict(mode="none", interfaces=[], routes=[], inherited_sockets=0)
_FILTER = dict(default="deny", policy="trusted-python-no-network-v1")
_BROKER = digest("invented independent cumulative quota broker v1")
_COLLECTOR = digest("invented independent Linux collector v1")
_PIDS = 32
_CPU = dict(quota_us=100000, period_us=100000)
_EVALUATOR = "isolated-evaluator"
_MAX_GAP_NS = 1_000_000_000


def _validate(manifest):
    check_json(manifest)
    if type(manifest) is not dict or type(manifest.get("provider")) is not dict:
        raise ValueError("missing provider freeze")
    validate_identity(manifest["provider"])
    limits = manifest.get("limits")
    meter.admit(limits, meter.total([]), meter.total([]))
    if limits["gpu_seconds"] != 0:
        raise ValueError("CPU-only rehearsal")
    jobs = manifest.get("assignments")
    if type(jobs) is not list or len(jobs) != 18:
        raise ValueError("expected a complete serial cycle")
    sessions = {_EVALUATOR}
    orders = set()
    labels = {}
    for i in range(6):
        group = jobs[3*i:3*i+3]
        for index, job in enumerate(group, 3*i):
            allowed = {"session", "block", "arm", "tools", "input_sha256", "truth_sha256",
                       "index", "scenario", "harness"}
            if type(job) is not dict or job.keys() - allowed:
                raise ValueError("missing assignment")
            session = job.get("session")
            _identifier(session)
            _hash(job.get("input_sha256"))
            _hash(job.get("truth_sha256"))
            if (session in sessions or type(job.get("block")) is not int or job["block"] != i
                    or job.get("arm") not in ("A", "B", "C")
                    or job.get("tools") is not (job["arm"] != "A")
                    or job["input_sha256"] != group[0]["input_sha256"]
                    or job["truth_sha256"] != group[0]["truth_sha256"]):
                raise ValueError("inconsistent assignment or private session")
            if (type(job.get("index", index)) is not int or job.get("index", index) != index
                    or "harness" in job and job["harness"] is not (job["arm"] == "C")):
                raise ValueError("assignment order or runtime drift")
            raw, truth = job["input_sha256"], job["truth_sha256"]
            if labels.setdefault(raw, truth) != truth:
                raise ValueError("conflicting keys for one input")
            sessions.add(session)
        orders.add(tuple(j["arm"] for j in group))
    if labels.keys() & set(labels.values()):
        raise ValueError("an evaluator key is exposed as a raw input")
    if orders != set(permutations("ABC")):
        raise ValueError("unbalanced rehearsal")


def _profile(index, role, contents, limits):
    # The host identity is disjoint. Inside each namespace the user is identical.
    return dict(
        image_sha256=digest(["invented rootfs", role, _PINS]), readonly_rootfs=True,
        process=dict(uid=1000, gid=1000, capabilities=[], no_new_privileges=True,
                     env={"HOME": "/home/worker", "TMPDIR": "/tmp", "XDG_CACHE_HOME": "/cache"}),
        linux=dict(host_uid=20000+index, host_gid=20000+index, namespaces=list(_NAMESPACES),
                   devices=[], network=deepcopy(_NETWORK), seccomp=deepcopy(_FILTER)),
        private=[dict(destination=path, type="tmpfs", mode="0700", uid=1000, gid=1000,
                      options=["nodev", "nosuid", "noexec"]) for path in _PRIVATE.values()],
        immutable=[dict(destination=path, sha256=pin, type="bind",
                        options=["ro", "nodev", "nosuid", "noexec", "private"])
                   for path, pin in contents.items()],
        cgroup={"cpu.max": _CPU.copy(), "memory.max": limits["memory_bytes"],
                "memory.swap.max": 0, "pids.max": _PIDS},
        supervisor=dict(limits=limits.copy(), max_gap_ns=_MAX_GAP_NS, kill="cgroup.kill",
                        broker_sha256=_BROKER))


def render(manifest):
    """Return deterministic container definitions. Only logical mount IDs exist."""
    _validate(manifest)
    jobs, limits = manifest["assignments"], manifest["limits"]
    profiles = {}
    for i, job in enumerate(jobs):
        mounts = {"/input": job["input_sha256"]}
        if job["tools"]:
            mounts["/tools"] = digest("invented B/C domain API v1")
        if job["arm"] == "C":
            mounts["/harness"] = digest("invented C runtime v1")
        profiles[job["session"]] = _profile(i, "participant", mounts, limits)
    # The evaluator receives no arm, session, schedule, fault or intervention
    # metadata. The blind inbox is a fixture inventory, not a score commitment.
    keys = sorted(j["truth_sha256"] for j in jobs[::3])
    inbox = sorted(j["input_sha256"] for j in jobs[::3])
    profiles[_EVALUATOR] = _profile(len(jobs), "evaluator", {
        "/keys": digest(keys), "/blind": digest(["invented blind inbox", inbox])}, limits)
    # The controller appends the summary after rendering. Verify it separately.
    frozen = {k: v for k, v in manifest.items() if k != "deployment"}
    return dict(kind="linux-rehearsal.v1", live_ready=False, protocol_sha256=digest(frozen),
                dependency_pins=_PINS.copy(), order=list(profiles), profiles=profiles,
                collector_sha256=_COLLECTOR,
                custody="external-append-only-fixture")


def _natural(value):
    if type(value) is not int or value < 0:
        raise ValueError("expected a nonnegative counter")
    return value


def supervise(samples, limits):
    """Reduce an external cgroup/broker trace. No process or signal operations.

    Samples start at allocation, before the first process. An order to stop is
    sticky. The group must be empty and the kill acknowledged before recovery.
    Absent or malformed telemetry invalidates the entire rehearsal.
    """
    meter.admit(limits, meter.total([]), meter.total([]))
    check_json(samples)
    if type(samples) is not list or not samples:
        raise ValueError("missing supervision")
    previous = reason = None
    counters = {"cpu_usec", "gpu_usec", "data_bytes", "memory_peak", "tokens", "cost", "oom_kill"}
    flags = {"cancelled", "usage_known", "kill_ack"}
    for i, row in enumerate(samples):
        _fields(row, counters | flags | {"monotonic_ns", "pids"})
        stamp = _natural(row["monotonic_ns"])
        pids = _natural(row["pids"])
        if any(type(row[key]) is not bool for key in flags):
            raise ValueError("ambiguous supervisor flags")
        for key in counters:
            count = _natural(row[key])
            if (previous is None and count) or (previous is not None and count < previous[key]):
                raise ValueError("dirty start or regressed cumulative counter")
        if previous is None:
            start = stamp
            if pids:
                raise ValueError("group is already populated")
        else:
            gap = stamp - previous["monotonic_ns"]
            if gap <= 0 or i > 1 and not previous["pids"]:
                raise ValueError("invalid chronology or reopened group")
            if gap > _MAX_GAP_NS:
                reason = reason or "lost_watchdog"
        if row["kill_ack"] and (reason is None or pids):
            raise ValueError("invalid group kill acknowledgement")
        if not row["usage_known"]:
            reason = reason or "unknown_usage"
        if row["cancelled"]:
            reason = reason or "cancelled"
        if row["oom_kill"] or pids > _PIDS:
            reason = reason or "cgroup_violation"
        # Compare in the collector's integer units to preserve exact boundaries.
        usages = dict(wall_seconds=stamp-start, cpu_seconds=row["cpu_usec"],
                      gpu_seconds=row["gpu_usec"], memory_bytes=row["memory_peak"],
                      data_bytes=row["data_bytes"], tokens=row["tokens"], cost=row["cost"])
        scales = dict(wall_seconds=10**9, cpu_seconds=10**6, gpu_seconds=10**6)
        for key, value in usages.items():
            cap = exact(limits[key])*scales.get(key, 1)
            if value > cap or pids and value == cap and key != "gpu_seconds":
                reason = reason or key
        if pids and not row["memory_peak"]:
            reason = reason or "missing_active_memory"
        # CPU accounting is in whole microseconds. Even with every permitted
        # process busy, an interval cannot exceed this bound plus rounding.
        if previous and (row["cpu_usec"]-previous["cpu_usec"]-1)*1000 > _PIDS*gap:
            reason = reason or "impossible_cpu"
        previous = row
    if reason:
        state = "quarantined" if row["kill_ack"] else "kill_group"
    elif len(samples) < 3 or pids:
        state = "incomplete"
    else:
        state = "closed"
    return dict(state=state, reason=reason)


def _observation(config, session, slot, timestamp):
    """Invent one collector transcript, including fresh mount and kernel IDs."""
    profile = config["profiles"][session]
    limits = profile["supervisor"]["limits"]
    base = 1000 + slot*100
    boundary = dict(
        namespaces={name: base+i for i, name in enumerate(_NAMESPACES)},
        host_namespaces={name: 100+i for i, name in enumerate(_NAMESPACES)},
        mounts={name: dict(device=42, inode=base+i, empty=True, private=True)
                for i, name in enumerate(_PRIVATE)},
        denied=dict.fromkeys(_PROBES, True), uid=profile["linux"]["host_uid"],
        seccomp_sha256=digest(_FILTER), network_policy_sha256=digest(_NETWORK),
        image_sha256=profile["image_sha256"])
    quota = dict(deepcopy(profile["cgroup"]), version=2, inode=base, kill_group=True,
                 initial=meter.total([]), enforced=limits.copy(), broker_sha256=_BROKER)
    proof = dict(kind="linux.v1", simulated=True, protocol_sha256=config["protocol_sha256"],
                 session=session, input_sha256=profile["immutable"][0]["sha256"],
                 observed_at=timestamp, expires_at=timestamp+60, boundary=boundary, quota=quota)
    # Simulated collector readbacks in the same normalized units as the policy.
    start = (timestamp+slot)*10**9
    initial = dict(monotonic_ns=start, cpu_usec=0, gpu_usec=0, memory_peak=0, pids=0,
                   oom_kill=0, data_bytes=0, tokens=0, cost=0,
                   usage_known=True, cancelled=False, kill_ack=False)
    active = dict(initial, monotonic_ns=start+1000, cpu_usec=1, memory_peak=1, pids=1)
    finished = dict(active, monotonic_ns=start+2000, pids=0)
    # Inert control-file text and independent read/write probe results. Neither
    # this producer nor the validator opens any host path or socket.
    kernel = {
        "cpu.max": "100000 100000\n", "pids.max": "32\n",
        "memory.max": str(limits["memory_bytes"])+"\n", "memory.swap.max": "0\n",
        "cgroup.events": "populated 0\nfrozen 0\n",
        "mounts": {m["destination"]: dict(read_sha256=m["sha256"], write_error="EROFS")
                   for m in profile["immutable"]},
        "network": dict(ipv4="EPERM", ipv6="EPERM", routes=[], inherited_sockets=0),
    }
    return dict(proof=proof, readback=deepcopy(profile), kernel=kernel,
                trace=[initial, active, finished])


def _kernel(data, profile):
    """Require finite cgroup v2 controls and probes covering every bind mount."""
    _fields(data, {"cpu.max", "pids.max", "memory.max", "memory.swap.max",
                   "cgroup.events", "mounts", "network"})
    for name, cap in profile["cgroup"].items():
        expected = [cap["quota_us"], cap["period_us"]] if name == "cpu.max" else [cap]
        raw = data[name]
        if type(raw) is not str or raw.split() != list(map(str, expected)):
            raise ValueError("cgroup v2 readback mismatch for " + name)
    if data["cgroup.events"] != "populated 0\nfrozen 0\n":
        raise ValueError("unexpected cgroup state after teardown")
    network = dict(ipv4="EPERM", ipv6="EPERM", routes=[], inherited_sockets=0)
    if digest(data["network"]) != digest(network):
        raise ValueError("network probes failed")
    _fields(data["mounts"], {m["destination"] for m in profile["immutable"]})
    for mount in profile["immutable"]:
        outcome = data["mounts"][mount["destination"]]
        if outcome != dict(read_sha256=mount["sha256"], write_error="EROFS"):
            raise ValueError("mutable or drifted input mount")


def fixture(config, timestamp=100):
    """Invent the collector's records. Retain the returned head separately."""
    records = [_observation(config, session, i, timestamp)
               for i, session in enumerate(config["order"])]
    return records, commitment(config, records)


def commitment(config, records):
    """A simulated custodian commits to the entire ordered history, including policy."""
    check_json(config)
    check_json(records)
    return digest(["external-custody.v1", config, records])


def preflight(manifest, config, records, *, expected_sha256, now):
    """Check a sealed rehearsal against an independently supplied custody head."""
    _hash(expected_sha256)
    if (commitment(config, records) != expected_sha256
            or digest(config) != digest(render(manifest))):
        raise ValueError("custody or deployment drift")
    profiles = config["profiles"]
    if type(records) is not list or len(records) != len(profiles):
        raise ValueError("missing collector records")
    allocated = set()
    last_stop = host = None
    order = config["order"]
    for session, record in zip(order, records):
        profile = profiles[session]
        _fields(record, {"proof", "readback", "trace", "kernel"})
        _kernel(record["kernel"], profile)
        if digest(record["readback"]) != digest(profile):
            raise ValueError("unexpected container, mount or quota readback")
        proof = record["proof"]
        meter.validate_linux(
            proof, expected_sha256=digest(proof), protocol_sha256=config["protocol_sha256"],
            session=session, input_sha256=profile["immutable"][0]["sha256"],
            limits=manifest["limits"], now=now)
        boundary, quota = proof["boundary"], proof["quota"]
        if (proof["simulated"] is not True or boundary["uid"] != profile["linux"]["host_uid"]
                or boundary["image_sha256"] != profile["image_sha256"]
                or boundary["network_policy_sha256"] != digest(_NETWORK)
                or boundary["seccomp_sha256"] != digest(_FILTER)
                or quota["broker_sha256"] != _BROKER
                or any(quota[k] != v for k, v in profile["cgroup"].items())):
            raise ValueError("collector disagrees with frozen policy")
        if host is not None and boundary["host_namespaces"] != host:
            raise ValueError("collector switched host")
        host = boundary["host_namespaces"]
        claims = {("namespace", n) for n in boundary["namespaces"].values()}
        claims.update(("mount", m["device"], m["inode"]) for m in boundary["mounts"].values())
        claims.add(("cgroup", quota["inode"]))
        if claims & allocated:
            raise ValueError("shared allocation")
        allocated.update(claims)
        trace = record["trace"]
        if supervise(trace, manifest["limits"])["state"] != "closed":
            raise ValueError("supervisor cannot certify group closure")
        if last_stop is not None and trace[0]["monotonic_ns"] <= last_stop:
            raise ValueError("overlapping executions")
        last_stop = trace[-1]["monotonic_ns"]
    summary = dict(live_ready=False, reason="simulated Linux rehearsal only", checked=len(order)-1,
                   evaluator_checked=True, config_sha256=digest(config), custody_sha256=expected_sha256)
    if "deployment" in manifest and digest(manifest["deployment"]) != digest(summary):
        raise ValueError("deployment summary mismatch")
    return summary


def exercise(manifest):
    """Deterministic offline controller hook, evaluated before sealing the manifest."""
    config = render(manifest)
    records, pin = fixture(config)
    return preflight(manifest, config, records, expected_sha256=pin, now=120)


def preview():
    """A self-contained invented configuration for runbook review."""
    from benchmark import preview as assignments
    jobs = [dict(arm=job["arm"], block=job["block"], tools=job["tools"],
                 session=job["workspace"], input_sha256=digest(["input", job["block"]]),
                 truth_sha256=digest(["key", job["block"]]))
            for job in assignments()["assignments"]]
    manifest = dict(assignments=jobs, limits=meter.LIMITS.copy(), provider=Fixture().identity())
    return dict(config=render(manifest), rehearsal=exercise(manifest))


if __name__ == "__main__":
    print(json.dumps(preview(), indent=2, allow_nan=False))
