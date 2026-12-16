"""Frozen, assignment-based analysis for the generated offline A/B/C pilot.

Only the controller sees this plan. Independent scoring precedes the join on
session. No participant, provider, file path or inference backend is needed.
"""
from collections import Counter
from fractions import Fraction
from itertools import permutations
from math import isfinite, log, sqrt
from random import Random

from harness.jsonutil import check_json
from ledger import digest
from observer import CAMPAIGN_LIMITS, Observer, exact, reported
from preflight import _hash


_ALPHA = .05
_MARGIN = .05
_CONTRASTS = {"C-B": "primary", "B-A": "secondary", "C-A": "secondary"}


def _schedule(assignments, limits):
    """Project to the original denominator. Repeated inputs form one cluster."""
    if type(assignments) is not list or not assignments or len(assignments) % 18:
        raise ValueError("expected complete six-order cycles")
    seen, schedule = set(), []
    for i, job in enumerate(assignments):
        block = i // 3
        if (type(job) is not dict or type(job.get("index")) is not int or job["index"] != i
                or type(job.get("block")) is not int or job["block"] != block
                or job.get("arm") not in ("A", "B", "C")
                or type(job.get("session")) is not str or not job["session"]
                or job["session"] in seen
                or job.get("rerun", False) is not False
                or digest(job.get("limits", limits)) != digest(limits)):
            raise ValueError("invalid assignment, shared session or unequal caps")
        _hash(job.get("input_sha256"))
        seen.add(job["session"])
        schedule.append({k: job[k] for k in ("index", "block", "session", "arm", "input_sha256")})
    for start in range(0, len(schedule), 18):
        orders = set()
        for i in range(start, start + 18, 3):
            jobs = schedule[i:i + 3]
            if len({j["input_sha256"] for j in jobs}) != 1:
                raise ValueError("unmatched inputs")
            orders.add(tuple(j["arm"] for j in jobs))
        if orders != set(permutations("ABC")):
            raise ValueError("unbalanced cycle")
    return schedule


def freeze(assignments, limits):
    """Bind this JSON value into the external manifest before the first grant."""
    if type(limits) is not dict or limits.keys() != CAMPAIGN_LIMITS:
        raise ValueError("seven common limits required")
    Observer(limits)  # Use exactly the observer's units, types and zero-cap rules.
    return dict(schema="paired-pilot.v1", assignments=_schedule(assignments, limits),
                limits=limits.copy(), contrasts=_CONTRASTS.copy(), alpha=_ALPHA,
                interval="two-sided weighted Hoeffding by input_sha256",
                criterion="primary lower bound strictly above margin", margin=_MARGIN,
                endpoint="unassisted verified completion with replay within all caps",
                missing="failure in assigned denominator", censor="last observed wall time",
                reruns="none; same-session resume with cumulative charges only",
                pilot_only=True, power_design=[
                    dict(seed=101, blocks=6, draws=1000, win=.30, loss=.05),
                    dict(seed=202, blocks=300, draws=1000, win=.30, loss=.05),
                    dict(seed=202, blocks=300, draws=1000, win=.15, loss=.15)])


def _radius(sum_squared_weights):
    # One independent input contributes a weighted difference in [-w, w].
    return sqrt(2 * log(2 / _ALPHA) * sum_squared_weights)


def simulate_power(*, seed, blocks, draws, win, loss):
    """IID planning scenarios. A draw is a complete fixed-size paired study."""
    if (type(seed) is not int or not 0 <= seed < 2**32
            or type(blocks) is not int or type(draws) is not int
            or blocks < 1 or draws < 1 or blocks * draws > 10_000_000
            or any(type(x) not in (float, int) or not 0 <= x <= 1 for x in (win, loss))
            or exact(win) + exact(loss) > 1):
        raise ValueError("invalid simulation design")
    uniform = Random(seed).random
    radius = _radius(1 / blocks)
    hits = 0
    for _ in range(draws):
        net = 0
        for _ in range(blocks):
            u = uniform()
            net += 1 if u < win else -1 if u < win + loss else 0
        hits += net / blocks - radius > _MARGIN
    power = hits / draws
    error = sqrt(log(2 / _ALPHA) / (2 * draws))
    return dict(seed=seed, blocks=blocks, draws=draws, win=win, loss=loss,
                hits=hits, power=power, mc_interval=[max(0, power - error), min(1, power + error)])


def _measurement(name, value):
    if value is None or type(value) is int and value >= 0:
        return value
    if (name.endswith("_seconds") or name == "cost") and type(value) is float:
        if isfinite(value) and value >= 0:
            return value
    raise ValueError("invalid measurement for " + name)


def _trial(job, row, limits):
    if row is None:
        row = dict(reason="missing_row", pending=False, success=False)
    elif (type(row.get("block")) is not int or row["block"] != job["block"]
          or "index" in row and (type(row["index"]) is not int or row["index"] != job["index"])
          or row.get("arm") != job["arm"]
          or row.get("input_sha256", job["input_sha256"]) != job["input_sha256"]
          or digest(row.get("limits", limits)) != digest(limits)
          or row.get("rerun", False) is not False):
        raise ValueError("assignment drift or rerun")
    pending, claimed = row.get("pending"), row.get("success")
    reason, verdict = row.get("reason"), row.get("verdict")
    assisted = row.get("interventions")
    counters = row.get("observed")
    if counters is None:
        counters = {}
    if (type(counters) is not dict or counters.keys() - CAMPAIGN_LIMITS
            or assisted is not None and (type(assisted) is not int or assisted < 0)
            or type(pending) is not bool or type(claimed) is not bool
            or reason is not None and (type(reason) is not str or not reason)
            or reason is not None and (reason == "pending") != pending
            or verdict is not None and type(verdict) is not dict):
        raise ValueError("invalid evaluation or observer record")
    missing, exceeded = [], []
    for key in sorted(limits):
        value = _measurement(key, counters.get(key))
        if value is None:
            missing.append(key)
        elif exact(value) > exact(limits[key]):
            exceeded.append(key)
    wall = counters.get("wall_seconds")
    first = _measurement("wall_seconds", row.get("time_to_valid"))
    censor = _measurement("wall_seconds", row.get("censored_at"))
    if first is not None and wall is not None and exact(first) > exact(wall):
        raise ValueError("event after last observation")
    if censor is not None and (first is not None or wall is None or exact(censor) != exact(wall)):
        raise ValueError("inconsistent censor time")
    if not reason:
        if pending:
            reason = "pending"
        elif assisted is None:
            reason = "unknown_interventions"
        elif assisted:
            reason = "assisted"
        elif exceeded:
            reason = "over_limit"
        elif missing:
            reason = "missing_metric"
        elif verdict is None:
            reason = "missing_result"
        elif verdict.get("replay_success") is not True:
            reason = "unverified_replay"
        elif not claimed or verdict.get("passed") is not True:
            reason = "failed_checks"
        elif first is None:
            reason = "missing_event_time"
    return dict(block=job["block"], arm=job["arm"], success=reason is None,
                reason=reason, pending=pending, unscored=verdict is None, interventions=assisted,
                missing_metrics=missing, exceeded=exceeded, cost=counters.get("cost"),
                time_to_valid=first if reason is None else None,
                censored_at=wall if reason else None)


def _arm(rows):
    successes = sum(r["success"] for r in rows)
    known = [exact(r["cost"]) for r in rows if r["cost"] is not None]
    unknown = sum(r["pending"] or r["cost"] is None for r in rows)
    accrued = sum(known)
    subtotal = reported(accrued) if known else None
    total = None if unknown else subtotal
    return dict(assigned=len(rows), successes=successes, success_rate=successes / len(rows),
                failures=dict(Counter(r["reason"] for r in rows if not r["success"])),
                censored=len(rows) - successes,
                unknown_censor_times=sum(not r["success"] and r["censored_at"] is None for r in rows),
                unscored=sum(r["unscored"] for r in rows), pending=sum(r["pending"] for r in rows),
                unknown_interventions=sum(r["interventions"] is None for r in rows),
                missing_metrics={key: sum(key in r["missing_metrics"] for r in rows)
                                 for key in sorted(CAMPAIGN_LIMITS)},
                unknown_costs=unknown, observed_cost=subtotal, total_cost=total,
                cost_per_assigned=None if unknown else reported(Fraction(accrued, len(rows))),
                cost_per_success=None if unknown or not successes else reported(Fraction(accrued, successes)))


def _contrast(left, right, role, radius):
    differences = [a["success"] - b["success"] for a, b in zip(left, right)]
    mean = sum(differences) / len(differences)
    interval = [max(-1, mean - radius), min(1, mean + radius)]
    return dict(role=role, assigned_pairs=len(differences), differences=differences,
                left_only=differences.count(1), right_only=differences.count(-1),
                ties=differences.count(0), mean=mean, interval=interval,
                missing_pairs=sum(a["unscored"] or b["unscored"] for a, b in zip(left, right)),
                threshold_met=interval[0] > _MARGIN if role == "primary" else None)


def report(plan, rows):
    """Join once after scoring. Omissions fail. Extras and replacements abort."""
    check_json(plan)
    if (type(plan) is not dict
            or digest(plan) != digest(freeze(plan.get("assignments"), plan.get("limits")))):
        raise ValueError("preregistration drift")
    sessions = {job["session"] for job in plan["assignments"]}
    by_id = {}
    for row in rows:
        check_json(row)
        if (type(row) is not dict or type(row.get("session")) is not str
                or row["session"] not in sessions or row["session"] in by_id):
            raise ValueError("unassigned or repeated result")
        by_id[row["session"]] = row
    trials = [_trial(j, by_id.get(j["session"]), plan["limits"]) for j in plan["assignments"]]
    groups = {arm: [r for r in trials if r["arm"] == arm] for arm in "ABC"}
    units = Counter(job["input_sha256"] for job in plan["assignments"][::3])
    radius = _radius(sum(v**2 for v in units.values()) / len(groups["A"])**2)
    contrasts = {name: _contrast(groups[name[0]], groups[name[2]], role, radius)
                 for name, role in _CONTRASTS.items()}
    return dict(plan_sha256=digest(plan), pilot_only=True, distinct_inputs=len(units),
                trials=trials, arms={arm: _arm(group) for arm, group in groups.items()},
                contrasts=contrasts, power=[simulate_power(**d) for d in plan["power_design"]])
