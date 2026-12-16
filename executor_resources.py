"""External accounting for serial, CPU-only, trusted local fixture processes.

The active controller owns one clock and waits for each child before settling.
Take separate samples for shared setup and independent verification. Reaped
child CPU and process high-water RSS are observations, not kernel enforcement.
Data means logical payload bytes and cost uses the fixture tariff.
"""
from dataclasses import dataclass
import math
import resource
import sys
import time

from harness.jsonutil import check_json
from ledger import digest
from observer import CAMPAIGN_LIMITS, exact
from preflight import _fields, _hash, _identifier

LIMITS = dict(tokens=10000, cost=100, wall_seconds=120, cpu_seconds=120,
              gpu_seconds=0, memory_bytes=2**30, data_bytes=2**28)


def _check(values, *, ceilings=False):
    _fields(values, CAMPAIGN_LIMITS)
    for name, value in values.items():
        if not (type(value) is int or (name.endswith("_seconds") or name == "cost")
                and type(value) is float and math.isfinite(value)):
            raise ValueError("missing or invalid measurement for " + name)
        if value < 0 or ceilings and not value and name not in ("gpu_seconds", "cost"):
            raise ValueError("invalid bound for " + name)
    return values


def _round(value, upward):
    """Round toward higher charges or lower allowances at the JSON boundary."""
    if type(value) is int:
        return value
    try:
        result = float(value)
        if (exact(result) < value if upward else exact(result) > value):
            result = math.nextafter(result, math.inf if upward else -math.inf)
        if math.isfinite(result):
            return result
    except OverflowError:
        pass
    raise ValueError("unrepresentable resource quantity")


def total(deltas):
    """Add disjoint intervals once. A peak is a maximum, never a delta."""
    values = dict.fromkeys(sorted(CAMPAIGN_LIMITS), 0)
    for row in deltas:
        for key, value in _check(row).items():
            if key == "memory_bytes":
                values[key] = max(values[key], value)
            else:
                values[key] += exact(value)
    return {key: _round(value, True) for key, value in values.items()}


def admit(limits, spent, reservation):
    """A missing counter or a projected overrun forbids another dispatch."""
    _check(limits, ceilings=True)
    for key, used in total([spent, reservation]).items():
        if exact(used) > exact(limits[key]):
            raise ValueError("exceeded " + key)


def remaining(limits, spent):
    admit(limits, spent, total([]))
    return {k: cap if k == "memory_bytes" else _round(exact(cap) - exact(spent[k]), False)
            for k, cap in limits.items()}


@dataclass(frozen=True)
class Sample:
    wall_ns: int
    parent_cpu_ns: int
    children_cpu_ns: int
    rss: int


def sample():
    if sys.platform not in ("linux", "darwin"):
        raise ValueError("unknown platform RSS units")
    parent = resource.getrusage(resource.RUSAGE_SELF)
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    # The two high-water marks may occur at different times or in previous
    # slots. Count both conservatively. One trusted child runs at a time.
    rss = (parent.ru_maxrss + children.ru_maxrss) * (1 if sys.platform == "darwin" else 1024)
    if rss <= 0:
        raise ValueError("unavailable memory measurement")
    return Sample(time.monotonic_ns(), time.process_time_ns(),
                  round((children.ru_utime + children.ru_stime) * 10**9), rss)


def delta(start, tokens=0, cost=0, data_bytes=0):
    stop = sample()
    if (type(start) is not Sample or stop.wall_ns < start.wall_ns
            or stop.parent_cpu_ns < start.parent_cpu_ns
            or stop.children_cpu_ns < start.children_cpu_ns):
        raise ValueError("invalid sample or counter regression")
    cpu = stop.parent_cpu_ns - start.parent_cpu_ns + stop.children_cpu_ns - start.children_cpu_ns
    return _check(dict(tokens=tokens, cost=cost, data_bytes=data_bytes,
                       wall_seconds=(stop.wall_ns - start.wall_ns) / 10**9,
                       cpu_seconds=cpu / 10**9, gpu_seconds=0, memory_bytes=stop.rss))


class _Deadline:
    def __init__(self, start, allowance, cancel):
        self.start = start
        self.allowance = _check(allowance).copy()
        self.cancel = cancel
        self.reason = None

    def is_set(self):
        """Event-compatible, sticky cancellation. Recheck all seven at settlement."""
        if self.reason is None:
            if self.cancel is not None and (
                    self.cancel() if callable(self.cancel) else self.cancel.is_set()):
                self.reason = "cancelled"
            else:
                usage = delta(self.start)
                for key in ("wall_seconds", "cpu_seconds", "memory_bytes"):
                    if usage[key] >= self.allowance[key]:
                        self.reason = key
                        break
        return self.reason is not None


def deadline(start, remaining, cancel=None):
    return _Deadline(start, remaining, cancel)


# One independent pre-dispatch observation per trial, supplied as data only.
# cpu.max bounds a rate. Require a separate cumulative CPU budget watchdog.
_NS = {"user", "pid", "mnt", "net", "ipc", "uts", "cgroup"}
_PRIVATE = {"root", "home", "scratch", "cache"}
_PROBES = {"checkout", "history", "labels", "other_trials", "input_write",
           "network", "gpu", "privilege_escalation", "controller", "host_paths"}
_MAX_AGE_SECONDS = 60


def _positive(value):
    if type(value) is not int or value <= 0:
        raise ValueError("expected a positive integer evidence field")
    return value


def _boundary(proof):
    _fields(proof, {"namespaces", "host_namespaces", "mounts", "denied", "uid",
                    "seccomp_sha256", "network_policy_sha256", "image_sha256"})
    ids = []
    for key in ("namespaces", "host_namespaces"):
        _fields(proof[key], _NS)
        ids.extend(_positive(n) for n in proof[key].values())
    if len(set(ids)) != len(ids):
        raise ValueError("shared or ambiguous Linux namespace")
    _positive(proof["uid"])
    _fields(proof["mounts"], _PRIVATE)
    for mount in proof["mounts"].values():
        _fields(mount, {"device", "inode", "empty", "private"})
        _positive(mount["device"])
        _positive(mount["inode"])
        if mount["empty"] is not True or mount["private"] is not True:
            raise ValueError("unclean workspace")
    if len({(m["device"], m["inode"]) for m in proof["mounts"].values()}) != len(_PRIVATE):
        raise ValueError("shared private directory")
    _fields(proof["denied"], _PROBES)
    if any(flag is not True for flag in proof["denied"].values()):
        raise ValueError("incomplete isolation probes")
    for key in ("seccomp_sha256", "network_policy_sha256", "image_sha256"):
        _hash(proof[key])


def _quota(quota, limits):
    _fields(quota, {"version", "inode", "cpu.max", "memory.max", "memory.swap.max",
                    "pids.max", "initial", "enforced", "kill_group", "broker_sha256"})
    _hash(quota["broker_sha256"])
    _positive(quota["inode"])
    _positive(quota["pids.max"])
    _fields(quota["cpu.max"], {"quota_us", "period_us"})
    ticks = _positive(quota["cpu.max"]["quota_us"])
    period = _positive(quota["cpu.max"]["period_us"])
    if (not 1000 <= ticks <= period <= 1000000
            or _positive(quota["version"]) != 2 or quota["kill_group"] is not True
            or _positive(quota["memory.max"]) != limits["memory_bytes"]
            or type(quota["memory.swap.max"]) is not int or quota["memory.swap.max"] != 0):
        raise ValueError("invalid cgroup v2 controls")
    if (digest(_check(quota["enforced"], ceilings=True)) != digest(limits)
            or digest(_check(quota["initial"])) != digest(total([]))):
        raise ValueError("quota evidence differs from freeze or starts with spent counters")


def validate_linux(proof, *, expected_sha256, protocol_sha256, session, input_sha256,
                   limits, now):
    """Validate the shape, custody pin, freshness and scope of one observation.

    The caller must supply independent expectations and current epoch seconds.
    A matching document cannot authenticate the collector or prove enforcement.
    """
    _hash(expected_sha256)
    _hash(protocol_sha256)
    _hash(input_sha256)
    _identifier(session)
    _positive(now)
    check_json(proof)
    _check(limits, ceilings=True)
    if limits["gpu_seconds"] != 0:
        raise ValueError("only CPU-only fixtures are supported")
    _fields(proof, {"kind", "simulated", "protocol_sha256", "session", "input_sha256",
                    "observed_at", "expires_at", "boundary", "quota"})
    if (proof["kind"] != "linux.v1" or type(proof["simulated"]) is not bool
            or proof["protocol_sha256"] != protocol_sha256 or proof["session"] != session
            or proof["input_sha256"] != input_sha256):
        raise ValueError("wrong Linux evidence scope")
    observed, expires = _positive(proof["observed_at"]), _positive(proof["expires_at"])
    if not observed <= now < expires <= observed + _MAX_AGE_SECONDS:
        raise ValueError("stale, future or long-lived Linux evidence")
    _boundary(proof["boundary"])
    _quota(proof["quota"], limits)
    if digest(proof) != expected_sha256:
        raise ValueError("Linux evidence differs from the independent pin")


def preflight(proof=None, **expected):
    """Report why this offline-only executor cannot authorize a real run."""
    if proof is None:
        reason = "missing Linux evidence"
    else:
        try:
            validate_linux(proof, **expected)
        except (TypeError, ValueError, RecursionError, OverflowError):
            reason = "invalid or stale Linux evidence"
        else:
            reason = ("simulated Linux evidence" if proof["simulated"]
                      else "no authenticated Linux collector or enforcement authority")
    return dict(live_ready=False, reason=reason)


def campaign_preflight(manifest, evidence=None):
    """Compare inert observations to every frozen slot. Never authorize launch."""
    if evidence is None:
        return preflight()
    _fields(evidence, {"proofs", "pins", "now"})
    sessions = {job["session"] for job in manifest["assignments"]}
    _fields(evidence["proofs"], sessions)
    _fields(evidence["pins"], sessions)
    private = set()
    simulated = False
    for job in manifest["assignments"]:
        session = job["session"]
        proof = evidence["proofs"][session]
        validate_linux(proof, session=session, protocol_sha256=digest(manifest),
                       input_sha256=job["input_sha256"], limits=manifest["limits"],
                       expected_sha256=evidence["pins"][session], now=evidence["now"])
        boundary = proof["boundary"]
        identities = {("namespace", value) for value in boundary["namespaces"].values()}
        identities.update(("directory", mount["device"], mount["inode"])
                          for mount in boundary["mounts"].values())
        identities.add(("cgroup", proof["quota"]["inode"]))
        if identities & private:
            raise ValueError("Linux proof reuses another slot's allocation")
        private.update(identities)
        simulated |= proof["simulated"]
    return dict(live_ready=False, checked=len(sessions),
                reason="simulated Linux evidence" if simulated else "unauthenticated Linux evidence")
