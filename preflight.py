"""Legacy preview declarations and shared snapshot validation.

The caller supplies an independently recorded SHA-256 commitment to the entire
specification, including the preview's seed, assignments and resource ceilings.
Paths describe a POSIX server. This checks declarations only. It cannot verify
artifacts, model availability, resolved paths or the truth of attestations.
Use campaign.validate_campaign for the independent byte and workspace checks.
There is no execution or launch interface.
"""
from datetime import date
from pathlib import PurePosixPath
import re

from harness.jsonutil import check_json
from ledger import digest


_INPUTS = {
    "brief_sha256", "raw_inputs_sha256", "task_definitions_sha256",
    "software_images_sha256", "tool_registry_sha256", "evaluator_rules_sha256",
    "labels_sha256",
}
_POLICIES = {"device_allocation_sha256", "storage_policy_sha256", "network_policy_sha256"}
_BOUNDARIES = {
    "clean_workspace", "fresh_session", "cold_cache", "private_state",
    "process_isolated", "filesystem_isolated", "read_only_inputs",
    "history_excluded", "checkout_excluded", "labels_hidden",
    "capabilities_enforced", "limits_enforced",
}


def _fields(value, names):
    if type(value) is not dict or value.keys() != names:
        raise ValueError(f"expected exactly these fields: {sorted(names)}")


def _identifier(value):
    if type(value) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value):
        raise ValueError("invalid identifier")


def _hash(value, lengths=(64,)):
    if (type(value) is not str or len(value) not in lengths
            or not re.fullmatch("[0-9a-f]+", value) or not int(value, 16)):
        raise ValueError("expected a nonzero lowercase hexadecimal digest")


def _model(model, shared):
    _fields(model, {"provider", "revision", "effort", "tier", "context_window",
                    "sampling", "unobservable", "fallback"})
    if (model["provider"] != "openai" or model["fallback"] is not False
            or model["effort"] != shared["effort"] or model["tier"] != shared["tier"]):
        raise ValueError("provider, effort and tier must be fixed without fallback")

    # This draft accepts only a dated snapshot identifier for the planned family.
    revision = model["revision"]
    pattern = re.escape(shared["model"]) + r"-([0-9]{4}-[0-9]{2}-[0-9]{2})"
    match = re.fullmatch(pattern, revision) if type(revision) is str else None
    if not match:
        raise ValueError("expected a dated model revision")
    date.fromisoformat(match.group(1))
    if type(model["context_window"]) is not int or model["context_window"] <= 0:
        raise ValueError("expected a positive context window")

    sampling = model["sampling"]
    _fields(sampling, {"temperature", "top_p", "seed"})
    unknown = model["unobservable"]
    if type(unknown) is not list:
        raise ValueError("expected an explicit list of unobservable settings")
    # Additional provider settings use provider.<name>. Never allow aliases
    # for an existing setting, resource ceiling or isolation attestation.
    reserved = model.keys() | sampling.keys() | shared.keys() | shared["limits"].keys() | _BOUNDARIES
    for name in unknown:
        _identifier(name)
        if name not in sampling:
            match = re.fullmatch(r"provider\.([a-z][a-z0-9_]*)", name)
            if not match or match.group(1) in reserved:
                raise ValueError("invalid unobservable provider setting")
    if len(set(unknown)) != len(unknown):
        raise ValueError("duplicate unobservable setting")
    for name, value in sampling.items():
        if (value is None) != (name in unknown):
            raise ValueError("unavailable sampling settings must be recorded explicitly")
        if value is None:
            continue
        if name == "seed":
            if type(value) is not int:
                raise ValueError("expected an integer sampling seed")
        elif type(value) not in (int, float) or not 0 <= value <= (2 if name == "temperature" else 1):
            raise ValueError("invalid sampling parameter")


def validate_settings(settings):
    """Shared strict snapshot contract for campaign and planner receipts."""
    check_json(settings)
    _model(settings, {"model": "gpt-6.3-astra", "effort": "high",
                      "tier": "standard", "limits": {}})
    # A missing sampling control must be declared unavailable. No other
    # setting, in particular fallback or billing, may be waived by a name.
    if set(settings["unobservable"]) - settings["sampling"].keys():
        raise ValueError("unknown provider settings cannot be frozen")


def _path(value):
    if type(value) is not str or not re.fullmatch(r"/[A-Za-z0-9._/-]+", value):
        raise ValueError("expected an absolute server path")
    path = PurePosixPath(value)
    if path.anchor != "/" or str(path) != value or ".." in path.parts:
        raise ValueError("expected a canonical server path")
    return path


def _claim_path(path, used):
    if any(path == old or path in old.parents or old in path.parents for old in used):
        raise ValueError("private paths overlap")
    used.add(path)


def _isolation(isolation, assignments):
    _fields(isolation, {job["workspace"] for job in assignments})
    roots = set()
    conversations = set()
    for row in isolation.values():
        _fields(row, {"root", "home", "scratch", "cache", "conversation", "verified"})
        _fields(row["verified"], _BOUNDARIES)
        if any(flag is not True for flag in row["verified"].values()):
            raise ValueError("unverified isolation or resource enforcement")
        root = _path(row["root"])
        _claim_path(root, roots)
        private = set()
        for name in ("home", "scratch", "cache"):
            path = _path(row[name])
            if root not in path.parents:
                raise ValueError("private path outside trial root")
            _claim_path(path, private)
        _identifier(row["conversation"])
        if row["conversation"] in conversations:
            raise ValueError("shared model conversation")
        conversations.add(row["conversation"])


def validate_freeze(spec, expected_sha256):
    """Raise ValueError for a changed, incomplete or inconsistent pilot declaration."""
    from benchmark import validate_preview

    _hash(expected_sha256)
    _fields(spec, {"schema", "plan", "repetitions", "inputs", "model", "environment", "isolation"})
    if type(spec["schema"]) is not int or spec["schema"] != 1:
        raise ValueError("invalid freeze schema")
    try:
        if digest(spec) != expected_sha256:
            raise ValueError("specification differs from the external commitment")
    except (TypeError, RecursionError) as exc:
        raise ValueError("expected a JSON specification") from exc

    plan = spec["plan"]
    validate_preview(plan)
    if type(spec["repetitions"]) is not int or spec["repetitions"] != 6:
        raise ValueError("the pilot requires six repetitions per arm")

    inputs = spec["inputs"]
    _fields(inputs, _INPUTS | {"harness_commit"})
    for name in _INPUTS:
        _hash(inputs[name])
    _hash(inputs["harness_commit"], (40, 64))
    _model(spec["model"], plan["shared"])

    environment = spec["environment"]
    _fields(environment, _POLICIES | {"server_id", "serial", "reset_between_trials"})
    _identifier(environment["server_id"])
    for name in _POLICIES:
        _hash(environment[name])
    if environment["serial"] is not True or environment["reset_between_trials"] is not True:
        raise ValueError("expected serial execution and state reset between trials")
    _isolation(spec["isolation"], plan["assignments"])
