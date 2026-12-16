"""Offline six-block campaign with independent commitments. No launcher.

A trusted caller supplies bytes from the selected sources, the actual domain
and registry, and two separately retained pins. The second pin commits to
pre-dispatch measurements. Replay never traverses paths from a saved report.
A digest does not establish provenance. Keep both pins outside participant
state. A local workspace probe cannot attest server isolation or live limits.
"""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, is_dataclass
from hashlib import sha256
from itertools import permutations
import inspect
import json
import os
from pathlib import Path
import stat

from harness.domain import fingerprint
from harness.jsonutil import check_json
from ledger import digest
from preflight import _fields, _hash, _identifier, validate_settings
from tool_registry import ToolRegistry


_ARTIFACTS = frozenset({
    "brief", "raw_inputs", "task", "image", "tools", "domain", "evaluator",
    "rules", "labels", "harness", "provider", "schema", "device", "storage", "network",
})
_LIMITS = frozenset({"tokens", "wall_seconds", "cpu_seconds", "gpu_seconds",
                     "cost", "memory_bytes", "data_bytes"})
_PRIVATE = ("home", "scratch", "cache")
_UNVERIFIED = ("host_isolation", "network_isolation", "provider", "hard_limits")


def _schedule(seed, nonce, shared):
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise ValueError("expected an unsigned 32-bit order seed")
    _hash(nonce)
    orders = sorted(permutations("ABC"), key=lambda order: digest([seed, order]))
    return [
        dict(arm=arm, block=block, shared_sha256=shared,
             workspace=digest(["workspace", nonce, block, index]),
             tools=arm in ("B", "C"), harness=arm == "C")
        for block, order in enumerate(orders) for index, arm in enumerate(order)
    ]


def _validate_spec(spec):
    check_json(spec)
    _fields(spec, {"version", "nonce", "seed", "limits", "settings", "artifacts",
                   "harness_commit", "registry_sha256", "implementation_sha256",
                   "assignments", "repetitions"})
    if (spec["version"] != "offline-campaign.v1"
            or type(spec["repetitions"]) is not int or spec["repetitions"] != 6):
        raise ValueError("expected one offline six-block campaign")
    validate_settings(spec["settings"])
    _fields(spec["limits"], _LIMITS)
    for key, value in spec["limits"].items():
        types = (int, float) if key.endswith("_seconds") or key == "cost" else (int,)
        if type(value) not in types or value < 0 or (value == 0 and key not in ("gpu_seconds", "cost")):
            raise ValueError("invalid common resource limit")
    _hash(spec["harness_commit"], (40, 64))
    _hash(spec["registry_sha256"])
    _hash(spec["implementation_sha256"])
    _fields(spec["artifacts"], _ARTIFACTS)
    for value in spec["artifacts"].values():
        _hash(value)
    shared = {k: v for k, v in spec.items() if k != "assignments"}
    expected = _schedule(spec["seed"], spec["nonce"], digest(shared))
    if digest(spec["assignments"]) != digest(expected):
        raise ValueError("assignment, capability, seed or common settings drift")


def _active_implementation(registry, domain):
    """Check the selected registry before allowing any worker instrumentation."""
    if not isinstance(registry, ToolRegistry):
        raise ValueError("expected a concrete typed tool registry")
    for owner, names in ((registry, ("validate", "execute")),
                         (domain, ("validate_prediction", "assess"))):
        for name in names:
            bound = getattr(owner, name, None)
            if (not inspect.ismethod(bound) or bound.__self__ is not owner
                    or bound.__func__ is not getattr(type(owner), name)):
                raise ValueError("unexpected domain or registry method override")
    operations = registry._operations
    if (not operations or any(name != op.name for name, op in operations.items())
            or ToolRegistry(registry.input_sha256, operations.values()).registry_sha256
            != registry.registry_sha256):
        raise ValueError("active registry differs from published schema")
    code = fingerprint(domain, registry)
    # A function from another trial can have identical source and different
    # captured pixels. Commit simple fixture data and references to registered
    # helpers separately. Opaque handles require a different offline contract.
    captures = {}
    for name, op in operations.items():
        values = {}
        for key, value in inspect.getclosurevars(op.handler).nonlocals.items():
            if inspect.isfunction(value):
                names = sorted(n for n, candidate in operations.items() if candidate.handler is value)
                if not names:
                    raise ValueError("unregistered captured helper")
                values[key] = ["operation", names]
            elif is_dataclass(value) and not isinstance(value, type) and value.__dataclass_params__.frozen:
                manifest = getattr(value, "manifest", None)
                if type(manifest) is not dict or digest(manifest) != registry.input_sha256:
                    raise ValueError("captured manifest differs from frozen inputs")
                values[key] = ["manifest", type(value).__module__, type(value).__qualname__,
                               registry.input_sha256]
            else:
                data = list(value) if type(value) is tuple else value
                check_json(data)
                values[key] = [type(value).__name__, digest(data)]
        captures[name] = values
    return digest([code, captures])


def build_campaign(seed, limits, settings, artifacts, registry, domain, *, harness_commit, nonce):
    """Compile a new manifest or recompute it for replay. Use a fresh random nonce."""
    _fields(artifacts, _ARTIFACTS)
    if any(type(data) is not bytes or not data for data in artifacts.values()):
        raise ValueError("expected nonempty artifact bytes")
    pins = {name: sha256(data).hexdigest() for name, data in artifacts.items()}
    if (pins["raw_inputs"] != registry.input_sha256
            or pins["tools"] != registry.implementation_sha256
            or pins["domain"] != domain.implementation_sha256):
        raise ValueError("selected inputs or implementation disagree with bytes")
    check_json(limits)
    check_json(settings)
    spec = dict(version="offline-campaign.v1", nonce=nonce, seed=seed,
                repetitions=6, limits=deepcopy(limits), settings=deepcopy(settings),
                artifacts=pins, harness_commit=harness_commit,
                registry_sha256=registry.registry_sha256,
                implementation_sha256=_active_implementation(registry, domain))
    spec["assignments"] = _schedule(seed, nonce, digest(spec))
    _validate_spec(spec)
    return spec


@contextmanager
def _directory(name, parent=None, *, create=False):
    if create:
        os.mkdir(name, 0o700, dir_fd=parent)
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def _measure(fd, names=()):
    info = os.fstat(fd)
    if (stat.S_IMODE(info.st_mode) != 0o700 or info.st_uid != os.getuid()
            or set(os.listdir(fd)) != set(names)):
        raise ValueError("nonprivate directory or residual trial state")
    return [info.st_dev, info.st_ino]


def _probe(spec, parent, create):
    """Use a trusted parent and fixed names only. Refuse aliases and warm caches."""
    _validate_spec(spec)
    slots = {}
    try:
        with _directory(Path(parent)) as base:
            owner = os.fstat(base)
            if owner.st_uid != os.getuid() or owner.st_mode & 0o022:
                raise ValueError("untrusted allocation parent")
            expected = {job["workspace"] for job in spec["assignments"]}
            if set(os.listdir(base)) != (set() if create else expected):
                raise ValueError("unexpected allocation contents")
            for job in spec["assignments"]:
                name = job["workspace"]
                with _directory(name, base, create=create) as root:
                    directories = {}
                    for private in _PRIVATE:
                        with _directory(private, root, create=create) as fd:
                            directories[private] = _measure(fd)
                    directories["root"] = _measure(root, _PRIVATE)
                slots[name] = dict(directories=directories, assignment_sha256=digest(job),
                                   session=digest(["session", name]))
    except OSError as exc:
        raise ValueError("invalid offline workspace") from exc
    return dict(version="local-probe.v1", campaign_sha256=digest(spec), slots=slots,
                unverified=list(_UNVERIFIED))


def synthetic_evidence(spec, parent):
    """Create empty private directories, measuring only observable local properties."""
    return _probe(spec, parent, True)


def verify_receipts(spec, expected_sha256, evidence, expected_evidence_sha256):
    """Verify saved isolation receipts against independent pins, without filesystem I/O."""
    _hash(expected_sha256)
    _hash(expected_evidence_sha256)
    _validate_spec(spec)
    check_json(evidence)
    if digest(spec) != expected_sha256 or digest(evidence) != expected_evidence_sha256:
        raise ValueError("external freeze or evidence commitment mismatch")
    _fields(evidence, {"version", "campaign_sha256", "slots", "unverified"})
    if (evidence["version"] != "local-probe.v1"
            or evidence["unverified"] != list(_UNVERIFIED)
            or evidence["campaign_sha256"] != expected_sha256):
        raise ValueError("invalid isolation evidence scope")
    slots = evidence["slots"]
    _fields(slots, {job["workspace"] for job in spec["assignments"]})
    seen = set()
    for job in spec["assignments"]:
        name = job["workspace"]
        row = slots[name]
        _fields(row, {"directories", "assignment_sha256", "session"})
        if row["assignment_sha256"] != digest(job) or row["session"] != digest(["session", name]):
            raise ValueError("cross-trial isolation evidence")
        _fields(row["directories"], {"root", *_PRIVATE})
        for pair in row["directories"].values():
            if (type(pair) is not list or len(pair) != 2
                    or any(type(x) is not int or x < 0 for x in pair)
                    or pair[1] == 0 or tuple(pair) in seen):
                raise ValueError("invalid or shared directory identity")
            seen.add(tuple(pair))


@dataclass(frozen=True)
class FrozenCampaign:
    """Detached read views. This object conveys no authorization to start a run."""
    _json: str
    sha256: str
    evidence_sha256: str
    live_ready = False

    @property
    def manifest(self):
        return json.loads(self._json)

    @property
    def assignments(self):
        return self.manifest["assignments"]

    @property
    def settings(self):
        return self.manifest["settings"]

    @property
    def limits(self):
        return self.manifest["limits"]

    def planner_binding(self, trial, action, schema):
        """Configuration only for a CLI-backed offline fixture. Never enables it."""
        _identifier(action)
        _hash(trial)
        check_json(schema)
        spec = self.manifest
        _validate_spec(spec)
        if digest(spec) != self.sha256:
            raise ValueError("changed campaign")
        if trial not in {digest(["session", slot["workspace"]]) for slot in spec["assignments"]}:
            raise ValueError("unassigned trial")
        artifacts = spec["artifacts"]
        if digest(schema) != artifacts["schema"]:
            raise ValueError("planner schema differs from campaign")
        return dict(trial=trial, action=action, campaign_sha256=self.sha256,
                    settings=spec["settings"], cli_sha256=artifacts["provider"],
                    schema_sha256=artifacts["schema"], token_ceiling=spec["limits"]["tokens"])


def validate_campaign(spec, expected_sha256, artifacts, registry, domain, evidence,
                      expected_evidence_sha256, *, parent):
    """Recompute artifact and implementation commitments and re-probe all slots."""
    verify_receipts(spec, expected_sha256, evidence, expected_evidence_sha256)
    actual = build_campaign(spec["seed"], spec["limits"], spec["settings"], artifacts,
                            registry, domain, harness_commit=spec["harness_commit"],
                            nonce=spec["nonce"])
    if digest(actual) != expected_sha256:
        raise ValueError("artifact or implementation commitment mismatch")
    if digest(_probe(actual, parent, False)) != expected_evidence_sha256:
        raise ValueError("workspace changed after measurement")
    return FrozenCampaign(json.dumps(actual, sort_keys=True), expected_sha256,
                          expected_evidence_sha256)
