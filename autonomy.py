"""C-only projection of proposed hypotheses and their measured outcomes.

The caller validates capabilities and ordinary actions, reserves each grant
and owns the durable journal. This projection is rebuilt solely by folding
settled receipts in order. Neither validation nor replay calls a provider.
Free text is inert. Only bounded numeric predicates affect the assessment.
"""
from copy import deepcopy
import json
from math import isfinite
import re

from harness.jsonutil import check_json
from ledger import digest


MAX_MEMORY = 5120
MAX_SAMPLES = 128
METRICS = ("flux", "uncertainty", "snr", "count")
STATISTICS = ("min", "max", "mean")
STOPPING = ("continue", "match", "contradiction", "always")


def schema():
    """Supplement the assigned operation registry without specifying a strategy."""
    return {
        "plan": {
            "required_on": ["raw", "stack"],
            "hypothesis": "Nonempty text up to 256 UTF-8 bytes",
            "prediction": {"metric": list(METRICS), "statistic": list(STATISTICS),
                           "interval": "Inclusive finite [lower, upper]"},
            "max_samples": [1, MAX_SAMPLES],
            "refs": "List of distinct prior measurement hashes",
            "revises": "Prior hypothesis ID or null. Cite its measurement to revise",
            "stopping": list(STOPPING)},
        "abandon": {"hypothesis": "Active hypothesis ID", "reason": "Nonempty text",
                    "refs": "Cite the associated measurement"}}


def _fields(value, fields):
    if type(value) is not dict or value.keys() != set(fields):
        raise ValueError("unexpected fields in scientific decision")


def _text(value):
    if type(value) is not str or not value.strip() or len(value.encode()) > 256:
        raise ValueError("invalid hypothesis or reason")


def _finite(value):
    if type(value) not in (int, float) or abs(value) > 1e100 or not isfinite(value):
        raise ValueError("expected bounded finite number")
    return value


def _prior(state, hypothesis, refs):
    """References must already belong to this trial, including the parent test."""
    prior = None
    evidence = set()
    for item in state["hypotheses"] if state else ():
        evidence.add(item["ref"])
        if item["id"] == hypothesis:
            prior = item
    if (type(refs) is not list
            or any(type(ref) is not str or ref not in evidence for ref in refs)
            or len(set(refs)) != len(refs)):
        raise ValueError("missing, duplicate or foreign evidence")
    if hypothesis is not None and (not prior or prior["ref"] not in refs
                                   or prior["status"] in ("revised", "abandoned")):
        raise ValueError("unknown, retired or uncited hypothesis")
    return prior


def _plan(state, decision):
    _fields(decision, ("op", "start", "stop", "stride", "plan"))
    plan = decision["plan"]
    _fields(plan, ("hypothesis", "prediction", "max_samples", "refs", "revises", "stopping"))
    _text(plan["hypothesis"])
    _prior(state, plan["revises"], plan["refs"])
    if plan["stopping"] not in STOPPING:
        raise ValueError("unknown stopping condition")
    start, stop, stride = (decision[k] for k in ("start", "stop", "stride"))
    bound = plan["max_samples"]
    if (any(type(v) is not int for v in (start, stop, stride, bound))
            or start > stop or stride <= 0 or not 1 + (stop - start) // stride <= bound <= MAX_SAMPLES):
        raise ValueError("measurement outside its declared reservation")
    prediction = plan["prediction"]
    _fields(prediction, ("metric", "statistic", "interval"))
    bounds = prediction["interval"]
    if (prediction["metric"] not in METRICS or prediction["statistic"] not in STATISTICS
            or type(bounds) is not list or len(bounds) != 2 or _finite(bounds[0]) > _finite(bounds[1])):
        raise ValueError("invalid prediction")


def validate(state, decision):
    """Validate the C extension before dispatch, in addition to shared validation."""
    if state is not None and state["status"] != "active":
        raise ValueError("no decisions after termination")
    check_json(decision)
    if type(decision) is not dict or type(decision.get("op")) is not str:
        raise ValueError("unknown decision")
    op = decision["op"]
    if op in ("raw", "stack"):
        _plan(state, decision)
    elif op == "abandon":
        _fields(decision, ("op", "hypothesis", "reason", "refs"))
        _text(decision["reason"])
        if decision["hypothesis"] is None:
            raise ValueError("abandonment requires a hypothesis")
        _prior(state, decision["hypothesis"], decision["refs"])
    elif op in ("stop", "abstain"):
        _fields(decision, ("op", "reason", "refs"))
        _text(decision["reason"])
        _prior(state, None, decision["refs"])
    elif op == "submit":
        _fields(decision, ("op", "value", "refs"))
        _prior(state, None, decision["refs"])
        if not decision["refs"]:
            raise ValueError("submission requires measurement evidence")
    elif op not in ("read", "test", "edit", "restore") or "plan" in decision:
        raise ValueError("unknown C action")


def _assess(decision, evidence):
    check_json(evidence)
    _fields(evidence, ("input_sha256", "start", "stop", "stride", "samples"))
    if type(evidence["input_sha256"]) is not str or not re.fullmatch("[0-9a-f]{64}", evidence["input_sha256"]):
        raise ValueError("missing input identity")
    if any(type(evidence[k]) is not int or evidence[k] != decision[k]
           for k in ("start", "stop", "stride")):
        raise ValueError("wrong measurement")
    expected = range(decision["start"], decision["stop"] + 1, decision["stride"])
    rows = evidence["samples"]
    if type(rows) is not list or len(rows) != len(expected):
        raise ValueError("incomplete measurement")
    prediction = decision["plan"]["prediction"]
    values = []
    for dx, row in zip(expected, rows):
        _fields(row, ("dx", "flux", "uncertainty", "count"))
        if (type(row["dx"]) is not int or row["dx"] != dx or _finite(row["uncertainty"]) <= 0
                or type(row["count"]) is not int or _finite(row["count"]) <= 0):
            raise ValueError("invalid measurement")
        snr = _finite(_finite(row["flux"]) / row["uncertainty"])
        values.append(snr if prediction["metric"] == "snr" else row[prediction["metric"]])
    statistic = prediction["statistic"]
    if statistic == "mean":
        measured = sum(values) / len(values)
    else:
        measured = (min if statistic == "min" else max)(values)
    low, high = prediction["interval"]
    return measured, low <= measured <= high


def advance(state, decision, evidence=None):
    """Fold a single authorized decision. Full observations remain in the journal."""
    validate(state, decision)
    updated = deepcopy(state) if state is not None else dict(status="active", hypotheses=[])
    op = decision["op"]
    if op in ("raw", "stack"):
        measured, matched = _assess(decision, evidence)
        if updated.setdefault("input_sha256", evidence["input_sha256"]) != evidence["input_sha256"]:
            raise ValueError("measurement from a different input")
        plan = decision["plan"]
        prior = _prior(updated, plan["revises"], plan["refs"])
        if prior:
            prior["status"] = "revised"
        ref = digest(evidence)
        result = "supported" if matched else "contradicted"
        item = dict(deepcopy(plan), ref=ref, measured=measured, assessment=result, status=result,
                    id=digest([len(updated["hypotheses"]), decision, ref]))
        updated["hypotheses"].append(item)
        if plan["stopping"] in ("always", "match" if matched else "contradiction"):
            updated.update(status="stopped", reason=plan["stopping"], refs=[ref])
    elif op == "abandon":
        prior = _prior(updated, decision["hypothesis"], decision["refs"])
        prior.update(status="abandoned", reason=decision["reason"], retirement_refs=decision["refs"][:])
    elif op in ("stop", "abstain"):
        updated.update(status="stopped" if op == "stop" else "abstained",
                       reason=decision["reason"], refs=decision["refs"][:])
    elif op == "submit":
        updated.update(status="submitted", refs=decision["refs"][:])
    return updated


def context(state, remaining):
    """Pack whole records, favoring current hypotheses and recent evidence."""
    if type(remaining) is not int or not 0 <= remaining <= 2**31:
        raise ValueError("expected nonnegative remaining turns")
    view = dict(status=state["status"] if state else "active", remaining=remaining, hypotheses=[])
    if not state:
        return view

    def retired(item):
        return item["status"] in ("revised", "abandoned")

    for item in sorted(reversed(state["hypotheses"]), key=retired):
        view["hypotheses"].append(deepcopy(item))
        if len(json.dumps(view, sort_keys=True, separators=(",", ":")).encode()) > MAX_MEMORY:
            view["hypotheses"].pop()
    return view
