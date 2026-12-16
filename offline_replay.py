"""Verify consistency of a saved synthetic cycle without invoking participants.

Score records are trusted inputs. The snapshot has neither signed records nor
independent worker receipts, so this cannot authenticate a coherent rewrite
or establish that the recorded work took place.
"""
import json

from benchmark import preview
from evaluator import aggregate, freeze
from ledger import digest


def _verify_capabilities(job, row):
    events = row["observation"]["events"]
    kinds = [e["kind"] for e in events]
    if ("tool" in kinds and not job["tools"]) or ("planning" in kinds and not job["harness"]):
        raise ValueError("event outside assigned capabilities")
    if row["success"]:
        # Only the fixed synthetic wiring check has this dispatch schedule.
        expected = ["setup", "provider", "tool" if job["tools"] else "orchestration"]
        if job["harness"]:
            expected = ["setup", "planning", "planning", "provider", "planning",
                        "planning", "tool", "orchestration"]
        if kinds != expected + ["orchestration", "finish"] or any(e["status"] != "ok" for e in events):
            raise ValueError("successful trace does not match the synthetic participant")


def verify_cycle(snapshot, seed=42) -> None:
    """Raise ValueError if the saved records disagree with the plan or summary."""
    plan = preview(seed)
    if type(snapshot) is not dict or snapshot.keys() != {"mode", "plan_sha256", "summary"}:
        raise ValueError("expected a synthetic cycle snapshot")
    if snapshot["mode"] != "synthetic-check" or snapshot["plan_sha256"] != digest(plan):
        raise ValueError("unexpected cycle mode or plan")
    summary = snapshot["summary"]
    if type(summary) is not dict or type(summary.get("trials")) is not list:
        raise ValueError("expected trial records")
    assignments = plan["assignments"]
    if len(summary["trials"]) != len(assignments):
        raise ValueError("expected one score for every assignment")

    rules = freeze(plan["shared"]["task"], 7, 0)
    limits_hash = digest(plan["shared"]["limits"])
    scores = {}
    try:
        # Reject non-JSON inputs that would change type when hashed, e.g. tuples.
        if json.loads(json.dumps(summary, allow_nan=False)) != summary:
            raise ValueError("expected a JSON summary")
        for job, trial in zip(assignments, summary["trials"]):
            if type(trial) is not dict:
                raise ValueError("expected a scored trial")
            row = trial.copy()
            for field in ("workspace", "block", "arm"):
                value = row.pop(field)
                if type(value) is not type(job[field]) or value != job[field]:
                    raise ValueError("trial does not match its assignment")
            if row["failure_reason"] == "missing_result":
                # This placeholder was synthesized by aggregate, not scored.
                # Omit the score so aggregate regenerates the canonical record.
                # The full summary digest below checks every field, including
                # the inferred task (null when the entire cycle is missing).
                continue
            if row["task"] != rules.task or row["rules_sha256"] != rules.sha256:
                raise ValueError("unexpected synthetic scoring rules")
            if digest(row["observation"]["limits"]) != limits_hash:
                raise ValueError("trial limits differ from the shared plan")
            _verify_capabilities(job, row)
            scores[job["workspace"]] = row

        # aggregate checks event totals and outcomes before rebuilding paired results.
        if digest(aggregate(assignments, scores)) != digest(summary):
            raise ValueError("summary differs from the recorded scores")
    except (KeyError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError("invalid cycle records") from exc
