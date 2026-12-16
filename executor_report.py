"""Blinded fixture verification and subsequent assignment-based aggregation."""
from statistics import stdev
from math import sqrt


def calibrated(history):
    """Any later edit invalidates the preceding calibration test."""
    current = None
    passed = False
    for row in history:
        result = row["result"]
        if row["op"] == "edit":
            current = result["digest"]
            passed = False
        elif row["op"] == "test":
            passed = current == result["digest"] and result["passed"] is True
    return passed


def assess(mission, raw, truth, observations, submission, coding, status, omission):
    """No arm, session, planner context, policy or worker access."""
    reason = None
    score = None
    if status != "submitted":
        reason = status
    elif omission == "missing_result":
        reason = "missing_result"
    elif omission == "missing_replay":
        reason = "missing_replay"
    else:
        score = mission.score(raw, truth, observations, submission)
        if not score["passed"] or score["replay_success"] is not True:
            reason = "failed_checks"
        elif not calibrated(coding):
            reason = "failed_calibration"
    return dict(success=reason is None, reason=reason, verdict=score)


def aggregate(rows):
    if len(rows) != 18:
        raise ValueError("incomplete denominator")
    by_pair = {(r["block"], r["arm"]): r for r in rows}
    if set(by_pair) != {(i, arm) for i in range(6) for arm in "ABC"}:
        raise ValueError("unpaired assignment")
    contrasts, arms = {}, {}
    for left, right in ("CB", "BA", "CA"):
        pairs = [(by_pair[i, left], by_pair[i, right]) for i in range(6)]
        differences = [a["success"] - b["success"] for a, b in pairs]
        contrasts[left + "-" + right] = dict(
            assigned_pairs=len(pairs), differences=differences,
            mean=sum(differences) / len(pairs), standard_error=stdev(differences) / sqrt(len(pairs)),
            missing_pairs=sum(a["verdict"] is None or b["verdict"] is None for a, b in pairs))
    for arm in "ABC":
        members = [by_pair[i, arm] for i in range(6)]
        pending = sum(m["pending"] for m in members)
        subtotal = sum(m["observed"]["cost"] for m in members)
        successes = sum(m["success"] for m in members)
        arms[arm] = dict(assigned=len(members), successes=successes,
                         missing_results=sum(m["reason"] == "missing_result" for m in members),
                         missing_replays=sum(m["reason"] == "missing_replay" for m in members),
                         unscored=sum(m["verdict"] is None for m in members),
                         pending=pending, observed_cost=subtotal,
                         total_cost=None if pending else subtotal,
                         cost_per_success=None if pending or not successes else subtotal / successes)
    return dict(trials=rows, contrasts=contrasts, arms=arms, live_ready=False)
