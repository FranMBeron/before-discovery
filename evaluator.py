"""Blinded offline checks for invented integer and binary tasks with a negative control.

The trusted controller supplies frozen rules, observation and independent
replay. Participants supply only the report. This contract neither runs
participant code nor establishes the provenance of controller inputs.
"""
from copy import deepcopy
from dataclasses import dataclass
from math import isfinite, sqrt
from statistics import stdev

from ledger import digest
from observer import Observer


@dataclass(frozen=True)
class Rules:
    task: str
    expected: int
    control: int
    binary: bool = False

    def __post_init__(self):
        if (type(self.task) is not str or not self.task.strip()
                or type(self.expected) is not int or type(self.control) is not int):
            raise ValueError("expected a task and two integer labels")

        if (type(self.binary) is not bool
                or self.task == "sky-pair.v1" and not self.binary
                or self.binary and (self.control != 0 or self.expected not in (0, 1))):
            raise ValueError("expected a binary nominal label and negative control")

    @property
    def sha256(self):
        mode = "binary-and-control-v1" if self.binary else "exact-integer-and-control-v1"
        return digest([mode, self.task, self.expected, self.control])


def freeze(task, expected, control):
    return Rules(task, expected, control, binary=task == "sky-pair.v1")


def freeze_binary(task, expected):
    return Rules(task, expected, 0, binary=True)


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


def _verdict(rules, report, replay, elapsed):
    """Compare blinded evidence only. No assignment, telemetry or runtime access."""
    error = control = classification = replay_success = None
    if (_evidence_valid(report)
            and (not rules.binary or (report["value"] in (0, 1) and report["control"] in (0, 1)))):
        error = abs(report["value"] - rules.expected)
        control = int(report["control"] != rules.control)
        if rules.binary:
            classification = ("F" if error else "T") + ("P" if report["value"] else "N")
        if replay is not None:
            replay_success = replay is not report and _evidence_valid(replay) and replay == report
    return dict(elapsed=elapsed, error=error, control_false_positives=control,
                classification=classification, replay_success=replay_success)


def _failure(item):
    if item["error"] is None:
        return "invalid_evidence"
    if item["control_false_positives"]:
        return "negative_control_failed"
    if item["error"]:
        return "incorrect"
    if item["replay_success"] is not True:
        return "missing_replay" if item["replay_success"] is None else "replay_failed"
    return None


def _outcome(observation, submissions):
    # Stable tie-break by original receipt order for identical timestamps.
    # When no result qualifies, describe the last submission and retain all
    # earlier classifications including false alarms in the audit trail.
    elapsed = observation["metrics"]["wall_seconds"]
    selected = next((s for s in submissions if _failure(s) is None),
                    submissions[-1] if submissions else None)
    if selected is None:
        selected = dict(error=None, control_false_positives=None,
                        replay_success=None, classification=None)
    reason = observation["failure_reason"] or _failure(selected)
    control = selected["control_false_positives"]
    classification = selected["classification"]
    nominal = None if control is None else int(classification == "FP")
    return {
        "success": reason is None, "failure_reason": reason,
        "validated_detections": int(_failure(selected) is None and classification != "TN"),
        "false_positives": None if control is None else nominal + control,
        "nominal_false_positives": nominal, "control_false_positives": control,
        "classification": classification, "submissions": submissions,
        "error": selected["error"], "replay_success": selected["replay_success"],
        "time_to_valid": selected["elapsed"] if reason is None else None,
        "censored_at": elapsed if reason is not None else None,
    }


def _check_time(value, last):
    if (type(value) not in (int, float) or last is None or not 0 <= value <= last):
        raise ValueError("submission time outside observation")


def score_submissions(rules, submissions, observation):
    """Use controller receipt times, independent of replay completion order.

    The controller supplies each elapsed/report/replay triple, including
    unavailable replays. Only evidence enters the blinded comparison. Apply
    common eligibility checks afterwards, across the complete observation.
    """
    _check_observation(observation)
    return _score_checked(rules, submissions, observation)


def _score_checked(rules, submissions, observation):
    if type(submissions) is not list:
        raise ValueError("expected a list of submissions")
    for entry in submissions:
        if type(entry) is not dict or entry.keys() != {"elapsed", "report", "replay"}:
            raise ValueError("unexpected submission fields")
        _check_time(entry["elapsed"], observation["metrics"]["wall_seconds"])
    # Object identity catches accidental reuse across submissions. The
    # controller must still ensure provenance for deserialized replay data.
    reports = {id(entry["report"]) for entry in submissions}
    verdicts = []
    for entry in submissions:
        row = _verdict(rules, **entry)
        if row["replay_success"] and id(entry["replay"]) in reports:
            row["replay_success"] = False
        verdicts.append(row)
    verdicts.sort(key=lambda row: row["elapsed"])
    return {
        "task": rules.task, "rules_sha256": rules.sha256, "observation": deepcopy(observation),
        **_outcome(observation, verdicts),
    }


def score(rules, report, observation, replay):
    """Compatibility entry point for fixtures submitting once at finish."""
    _check_observation(observation)
    elapsed = observation["metrics"]["wall_seconds"]
    entries = [] if elapsed is None or report is None else [
        dict(elapsed=elapsed, report=report, replay=replay)]
    return _score_checked(rules, entries, observation)


def _check_score(row):
    """Recheck consistency. The controller remains responsible for authentic scores."""
    if type(row) is not dict:
        raise ValueError("expected a score")
    fields = row.copy()
    try:
        task = fields.pop("task")
        rule_hash = fields.pop("rules_sha256")
        binary_hashes = {freeze_binary(task, label).sha256: label for label in (0, 1)}
        observation = fields.pop("observation")
        _check_observation(observation)
        submissions = fields["submissions"]
        if type(submissions) is not list:
            raise ValueError("invalid submission history")
        previous = 0
        for item in submissions:
            if type(item) is not dict or item.keys() != {
                    "elapsed", "error", "control_false_positives", "classification", "replay_success"}:
                raise ValueError("invalid submission verdict")
            _check_time(item["elapsed"], observation["metrics"]["wall_seconds"])
            if item["elapsed"] < previous:
                raise ValueError("unordered submission history")
            previous = item["elapsed"]
            error, control = item["error"], item["control_false_positives"]
            replay, code = item["replay_success"], item["classification"]
            if error is None:
                if not (control is None and replay is None and code is None):
                    raise ValueError("inconsistent missing evidence")
            elif (type(error) is not int or error < 0 or type(control) is not int
                  or control not in (0, 1) or (replay is not None and type(replay) is not bool)
                  or (code is not None and (code not in ("TP", "TN", "FP", "FN")
                                             or error != int(code.startswith("F"))))):
                raise ValueError("invalid evidence metrics")
            if error is not None:
                if rule_hash in binary_hashes:
                    if code is None or binary_hashes[rule_hash] != int(code in ("TP", "FN")):
                        raise ValueError("classification disagrees with binary rule")
                elif code is not None:
                    raise ValueError("classification requires binary rules")
        if digest(fields) != digest(_outcome(observation, submissions)):
            raise ValueError("inconsistent score")
    except (KeyError, TypeError) as error:
        raise ValueError("invalid score") from error


def _arm_summary(rows):
    count = len(rows)
    successes = sum(row["success"] for row in rows)
    costs = [row["observation"]["metrics"]["cost"] if row["observation"] else None
             for row in rows]
    known = [cost for cost in costs if cost is not None]
    try:
        subtotal = sum(known) if known else None
        if subtotal is not None and not isfinite(subtotal):
            raise ValueError("non-finite aggregate cost")
    except OverflowError as exc:
        raise ValueError("aggregate cost exceeds numeric range") from exc
    total = subtotal if len(known) == count else None
    submissions = [item for row in rows for item in row["submissions"] or ()]
    binary = [item for item in submissions if item["classification"] is not None]
    controls = [item["control_false_positives"] for item in submissions
                if item["control_false_positives"] is not None]
    return {
        "assigned": count, "successes": successes, "success_rate": successes / count,
        # Report every attempted false alarm, even when a later submission
        # supplies the first verified result. Preserve unknown denominators.
        "submissions": len(submissions),
        "binary_submissions": len(binary),
        "observed_controls": len(controls),
        "nominal_false_positives": sum(r["classification"] == "FP" for r in binary) if binary else None,
        "control_false_positives": sum(controls) if controls else None,
        "missing_results": sum(row["observation"] is None for row in rows),
        "missing_replays": sum(row["replay_success"] is None for row in rows),
        "classifications": {code: sum(row["classification"] == code for row in rows)
                            for code in ("TP", "TN", "FP", "FN")},
        "missing_metrics": {
            name: sum(not row["observation"] or row["observation"]["metrics"][name] is None
                      for row in rows)
            for name in ("tokens", "cpu_seconds", "wall_seconds", "gpu_seconds",
                         "memory_bytes", "data_bytes", "cost")
        },
        "missing_costs": count - len(known), "observed_costs": len(known),
        "observed_cost": subtotal,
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
                   "replay_success": None, "rules_sha256": None, "classification": None,
                   "nominal_false_positives": None, "control_false_positives": None,
                   "submissions": None}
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
            "role": "primary" if left == "C" and right == "B" else "secondary",
            "missing_pairs": sum(group[left]["observation"] is None
                                 or group[right]["observation"] is None for group in blocks.values()),
            "left_only": differences.count(1), "right_only": differences.count(-1),
            "discordant_pairs": n - differences.count(0),
            "assigned_pairs": n, "pairs": pairs, "mean_difference": sum(differences) / n,
            "standard_error": stdev(differences) / sqrt(n) if n > 1 else None,
        }
    trials = [dict(row, task=task, block=block, arm=arm) for block, group in blocks.items()
              for arm, row in group.items()]
    return {"task": task, "arms": arms, "contrasts": contrasts, "trials": deepcopy(trials)}
