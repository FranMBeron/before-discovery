"""Blinded offline checks for an invented integer task with a negative control.

The trusted controller supplies frozen rules, observation and independent
replay. Participants supply only the report. This contract neither runs
participant code nor establishes the provenance of controller inputs.
"""
from copy import deepcopy
from dataclasses import dataclass
from math import sqrt
from statistics import stdev

from ledger import digest
from observer import Observer


@dataclass(frozen=True)
class Rules:
    task: str
    expected: int
    control: int

    def __post_init__(self):
        if (type(self.task) is not str or not self.task.strip()
                or type(self.expected) is not int or type(self.control) is not int):
            raise ValueError("expected a task and two integer labels")

    @property
    def sha256(self):
        return digest(["exact-integer-and-control-v1", self.task, self.expected, self.control])


def freeze(task, expected, control):
    return Rules(task, expected, control)


def _evidence_valid(report):
    if type(report) is not dict or report.keys() != {"value", "control", "evidence_sha256"}:
        return False
    evidence = {name: report[name] for name in ("value", "control")}
    return (all(type(value) is int for value in evidence.values())
            and type(report["evidence_sha256"]) is str
            and digest(evidence) == report["evidence_sha256"])


def _check_observation(observation):
    # Recompute from neutral events so edited totals cannot confer success.
    try:
        observer = Observer(observation["limits"])
        for event in observation["events"]:
            observer.record(**event)
        if digest(observer.summary()) != digest(observation):
            raise ValueError("observation does not match events")
    except (TypeError, KeyError) as error:
        raise ValueError("invalid external observation") from error


def score(rules, report, observation, replay):
    """Score one final submission. Invalid or absent reports remain failures.

    With one submission, finish is the earliest possible verified result.
    Missing independent replay is unknown and cannot qualify for success.
    """
    _check_observation(observation)
    error = false_positives = replay_success = None
    if _evidence_valid(report):
        error = abs(report["value"] - rules.expected)
        false_positives = int(report["control"] != rules.control)
        if replay is not None:
            # Detect accidental reuse. The controller must still verify provenance.
            replay_success = replay is not report and _evidence_valid(replay) and replay == report
    return {
        "task": rules.task, "rules_sha256": rules.sha256, "observation": deepcopy(observation),
        **_outcome(observation, error, false_positives, replay_success),
    }


def _outcome(observation, error, false_positives, replay_success):
    reason = observation["failure_reason"]
    if error is None:
        if false_positives is not None or replay_success is not None:
            raise ValueError("inconsistent missing evidence")
        reason = reason or "invalid_evidence"
    else:
        if (type(error) is not int or error < 0 or type(false_positives) is not int
                or false_positives not in (0, 1)
                or (replay_success is not None and type(replay_success) is not bool)):
            raise ValueError("invalid evidence metrics")
        if false_positives:
            reason = reason or "negative_control_failed"
        elif error:
            reason = reason or "incorrect"
        elif replay_success is not True:
            reason = reason or ("missing_replay" if replay_success is None else "replay_failed")
    elapsed = observation["metrics"]["wall_seconds"]
    return {
        "success": reason is None, "failure_reason": reason,
        "validated_detections": int(error == 0 and false_positives == 0 and replay_success is True),
        "false_positives": false_positives, "error": error, "replay_success": replay_success,
        "time_to_valid": elapsed if reason is None else None,
        "censored_at": elapsed if reason is not None else None,
    }


def _check_score(row):
    """Recheck consistency. The controller remains responsible for authentic scores."""
    if type(row) is not dict:
        raise ValueError("expected a score")
    fields = row.copy()
    try:
        fields.pop("task")
        fields.pop("rules_sha256")
        observation = fields.pop("observation")
        _check_observation(observation)
        expected = _outcome(observation, fields["error"], fields["false_positives"],
                            fields["replay_success"])
        if digest(fields) != digest(expected):
            raise ValueError("inconsistent score")
    except (KeyError, TypeError) as error:
        raise ValueError("invalid score") from error


def _arm_summary(rows):
    count = len(rows)
    successes = sum(row["success"] for row in rows)
    costs = [row["observation"]["metrics"]["cost"] if row["observation"] else None
             for row in rows]
    total = sum(costs) if None not in costs else None
    return {
        "assigned": count, "successes": successes, "success_rate": successes / count,
        "total_cost": total,
        "cost_per_assigned": total / count if total is not None else None,
        "cost_per_success": total / successes if successes and total is not None else None,
    }


def aggregate(assignments, results):
    """Unblind trusted scores against one validated task plan.

    Assignment blocks are replicates. A missing score contributes a failure
    with unknown observation time and cost. The standard error describes
    variation in paired differences across the assigned blocks.
    """
    blocks = {}
    seen = set()
    contracts = set()
    for job in assignments:
        workspace, arm, block = job["workspace"], job["arm"], job["block"]
        group = blocks.setdefault(block, {})
        if workspace in seen or arm not in {"A", "B", "C"} or arm in group:
            raise ValueError("duplicate assignment or invalid arm")
        seen.add(workspace)
        row = results.get(workspace)
        if row is None:
            row = {"success": False, "failure_reason": "missing_result",
                   "observation": None, "time_to_valid": None, "censored_at": None,
                   "validated_detections": None, "false_positives": None, "error": None,
                   "replay_success": None, "rules_sha256": None}
        else:
            _check_score(row)
            contracts.add((row["task"], row["rules_sha256"], digest(row["observation"]["limits"])))
        group[arm] = dict(row, workspace=workspace)
    if not blocks or any(group.keys() != {"A", "B", "C"} for group in blocks.values()):
        raise ValueError("expected matched A/B/C assignments")
    if results.keys() - seen or len(contracts) > 1:
        raise ValueError("unassigned result or mismatched scoring contract")
    task = next(iter(contracts))[0] if contracts else None
    arms = {arm: _arm_summary([group[arm] for group in blocks.values()]) for arm in "ABC"}
    contrasts = {}
    for left, right in ("CB", "BA", "CA"):
        pairs = [{"task": task, "block": block,
                  "difference": group[left]["success"] - group[right]["success"]}
                 for block, group in blocks.items()]
        differences = [pair["difference"] for pair in pairs]
        n = len(pairs)
        contrasts[left + "-" + right] = {
            "assigned_pairs": n, "pairs": pairs, "mean_difference": sum(differences) / n,
            "standard_error": stdev(differences) / sqrt(n) if n > 1 else None,
        }
    trials = [dict(row, task=task, block=block, arm=arm) for block, group in blocks.items()
              for arm, row in group.items()]
    return {"task": task, "arms": arms, "contrasts": contrasts, "trials": deepcopy(trials)}
