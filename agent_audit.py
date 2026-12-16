"""Replay an opaque participant transcript and independently remeasure generated data."""
from hashlib import sha256
import json
import math

from dispatch_ledger import replay
from evaluator import freeze_binary, score_submissions
from ledger import digest
from observer import Observer
from sky_check import decisions, reference


def observe(row, protocol, limits):
    raw = replay(row["session"], protocol, limits, row["records"])
    observer = Observer(limits)
    unresolved = bool(row["records"] and row["records"][-1]["claimed"]
                      and row["records"][-1]["receipt"] is None)
    for event in raw["events"]:
        if unresolved and event is raw["events"][-1]:
            # The controller measured CPU, peak RSS and traffic through
            # reaping even though the action itself has no usage receipt.
            event["usage"] = dict(row["tail"], input_tokens=None, output_tokens=None,
                                  cached_tokens=None, reasoning_tokens=None, cost=None)
            event["elapsed"] = row["elapsed"]
        observer.record(**event)
    if not unresolved:
        observer.record("orchestration", row["elapsed"], usage=row["tail"])
    observer.record("finish", row["elapsed"], status=row["status"])
    return observer.summary()


def _expect(actual, expected):
    if digest(actual) != digest(expected):
        raise ValueError("unexpected evidence in coding transcript")


def _close(actual, expected):
    if type(actual) is not float or not math.isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-7):
        raise ValueError("measurement disagrees with independent aperture")


def _context(prompt, previous, origin):
    """Reconstruct the complete, bounded evidence visible to this proposal."""
    observations, hypotheses, refs = [], [], []
    for i, (dx, sample) in enumerate(previous):
        observation = dict(key=f"tool-{i}", summary=json.dumps(dict(sample, dx=dx, dy=0), sort_keys=True),
                           artifact_sha256=digest(sample), failed=False)
        ref = digest(dict(trial_id=origin, observation=observation))
        observations.insert(0, dict(type="observation", ref=ref, **observation))
        hypotheses.insert(0, dict(type="hypothesis", key=f"plan-{i}",
                                  prediction=json.dumps(dict(min_snr=15., unit="adu")),
                                  refs=refs.copy(), supported=sample["flux"]/sample["uncertainty"] >= 15,
                                  resolution_refs=[ref]))
        refs.insert(0, ref)
    # All three prior measurements and hypotheses fit in the frozen context.
    expected = "\n".join(json.dumps(r, separators=(",", ":")) for r in observations + hypotheses)
    if len(expected.encode()) > 4096 or expected != prompt["context"]:
        raise ValueError("invalid private evidence history")
    return refs


def _operations(records):
    for i, record in enumerate(records):
        if record["kind"] in ("setup", "orchestration"):
            continue
        receipt = record["receipt"]
        if not record["settled"]:
            raise ValueError("unsettled action in completed session")
        if receipt["status"] == "failed":
            if record["kind"] != "provider" or records[i+1]["kind"] != "retry":
                raise ValueError("unexpected retry sequence")
            _expect(records[i+1]["payload"], record["payload"])
            _expect(receipt["result"], {"failed": True})
            continue
        if record["kind"] == "retry" and records[i-1]["receipt"]["status"] != "failed":
            raise ValueError("unearned retry")
        if receipt["status"] != "ok":
            raise ValueError("unexpected intermediate failure")
        yield record


def verify_transcript(request, records, final, origin):
    """No runtime, planner, workbench, registered operation or dispatch callback."""
    actions = iter(_operations(records))
    tools, memory = request["route"] != "raw", request["route"] == "runtime"
    source = request["input_sha256"]

    def take(kind, command=None):
        item = next(actions)
        if ("provider" if item["kind"] == "retry" else item["kind"]) != kind:
            raise ValueError("operation order or capability mismatch")
        if command is not None:
            _expect(item["payload"], command)
        return item["payload"], item["receipt"]["result"]

    def prompt(phase, **more):
        return dict(brief=request["brief"], input_sha256=source, phase=phase, **more)

    _, edit = take("provider", dict(prompt=prompt("edit")))
    _expect(edit, {"op": "write", "program": ["x", "y", "/"]})
    _, saved = take("coding", edit)
    _expect(saved, {"program_sha256": digest(edit["program"])})
    _, test = take("provider", dict(prompt=prompt("test", **saved)))
    _expect(test, dict(op="test", values=[6., 2.]))
    _expect(take("coding", test)[1], dict(value=3.))
    previous, ratios = [], []
    for step in range(4):
        plan, reply = take("provider")
        expected = prompt("plan", tools=tools, steps=step)
        refs = []
        if memory:
            refs = _context(plan["prompt"], previous, origin)
            expected["context"] = plan["prompt"]["context"]
            if not plan["claim"].startswith(f"plan-{step}-"):
                raise ValueError("foreign C plan")
            _expect(plan, dict(prompt=expected, claim=plan["claim"]))
        else:
            expected["samples"] = ratios
            _expect(plan, dict(prompt=expected))
        if step < 3:
            dx = (0, 2, -2)[step]
        else:
            best = max(ratios[1:], key=lambda item: item["snr"])
            if best["snr"] < 3:
                reason = "Neither side supports another measurement"
                _expect(reply, dict(abstain=reason, refs=refs))
                _expect(final, dict(status="abstention", reason=reason, state_sha256=final["state_sha256"]))
                if next(actions, None) is not None:
                    raise ValueError("operation after abstention")
                return None
            dx = best["dx"] * 2
        if tools:
            args = dict(input_sha256=source, dx=dx, dy=0)
            _expect(reply, dict(name="stack.v1", arguments=args, stop="always" if step == 3 else "continue",
                                refs=refs, max_tokens=1, prediction=dict(unit="adu", min_snr=15.)))
            work, result = take("tool")
            command = dict(name="stack.v1", arguments=args)
            if memory:
                if not work["claim"].startswith(f"tool-{step}-"):
                    raise ValueError("foreign C tool claim")
                command["claim"] = work["claim"]
            _expect(work, command)
        else:
            if reply.get("op") != "reduce" or reply.get("unit") != "adu":
                raise ValueError("expected ordinary array reduction")
            sigma = ["mad_all", 1.4826, "*"]
            _expect(reply, dict(op="reduce", boxes=[[9+i+dx, 11, 3, 3] for i in range(5)],
                                unit="adu", outputs={
                                    "flux": ["total", "count", "median_all", "*", "-", "mean"],
                                    "uncertainty": sigma + sigma + ["*", "count", "*", "sum", "sqrt", 5, "/"]}))
            _, result = take("coding", reply)
        if result.keys() != {"unit", "flux", "uncertainty"} or result["unit"] != "adu":
            raise ValueError("invalid measurement")
        oracle = reference(request["inputs"], [dx])[0]
        for key in ("flux", "uncertainty"):
            _close(result[key], oracle[key])
        inputs = [result["flux"], result["uncertainty"]]
        _, tested = take("coding", dict(op="test", values=inputs))
        _expect(tested, dict(value=inputs[0] / inputs[1]))
        previous.append((dx, result))
        ratios.append(dict(dx=dx, snr=tested["value"]))
    if next(actions, None) is not None:
        raise ValueError("unexpected additional actions")
    _expect(final["report"], decisions([previous[0][1], previous[-1][1]]))
    return decisions(reference(request["inputs"], [0, previous[-1][0]]))


def _check_readback(request, checkpoint, records, final):
    """Bind the independent controller's previously validated readback to the transcript."""
    if request["route"] != "runtime":
        if checkpoint is not None or final["state_sha256"] is not None:
            raise ValueError("unexpected private state")
        return
    if (type(checkpoint) is not str or len(checkpoint) > 131072
            or sha256(checkpoint.encode()).hexdigest() != final["state_sha256"]):
        raise ValueError("foreign state commitment")
    body = json.loads(checkpoint)
    signature = body.pop("sha256")
    if (signature != digest(body) or body["trial_id"] != request["session"]
            or body["input_sha256"] != request["input_sha256"]
            or body["token_limit"] != request["limits"]["tokens"] - 2 * sum(
                r["kind"] in ("provider", "retry") and "claim" not in r["payload"] for r in records)):
        raise ValueError("foreign checkpoint")
    claims = [r for r in records if "claim" in r["payload"] and r["receipt"]["status"] == "ok"]
    if len(claims) != len(body["records"]):
        raise ValueError("incomplete private records")
    if (body.keys() != {"schema", "trial_id", "protocol_sha256", "input_sha256", "token_limit", "records"}
            or type(body["schema"]) is not int or body["schema"] != 1):
        raise ValueError("unexpected checkpoint schema")
    remaining = body["token_limit"]
    origin = history = digest([body["trial_id"], body["protocol_sha256"], body["input_sha256"], remaining])
    for i, (claim, saved) in enumerate(zip(claims, body["records"])):
        payload, result = claim["payload"], claim["receipt"]["result"]
        if i % 2 == 0:
            kind, tokens, used = "plan", 2, 2
            proposal = dict(input_sha256=request["input_sha256"], remaining=remaining,
                            context=payload["prompt"]["context"])
            receipt = dict(proposal=result)
        else:
            kind, tokens, used = "tool", 1, 0
            proposal = claims[i-1]["receipt"]["result"]
            receipt = dict(result=result)
        signature = digest([history, kind, i//2, proposal, tokens])
        key = f"{kind}-{i//2}-{signature}"
        _expect(payload["claim"], key)
        _expect(saved, dict(key=key, tokens=tokens, proposal=proposal, receipt=receipt, used=used))
        remaining -= used
        history = digest([history, saved])
    return origin


def _closeout(request, row, final):
    records = row["records"]
    allowed = {"status", "state_sha256", "report" if row["status"] == "ok" else "reason"}
    if (final.keys() != allowed or row["terminal_cause"] != final.get("reason", "submitted")
            or records[0]["kind"] != "setup" or records[-1]["kind"] != "orchestration"):
        raise ValueError("unexpected terminal state")
    raw_bytes = len(json.dumps(request, sort_keys=True, separators=(",", ":")).encode())
    reads = 0
    for i, r in enumerate(records):
        receipt = r["receipt"]
        usage = receipt["usage"]
        if (r["kind"] in ("setup", "orchestration") and receipt["status"] != "ok"
                or i > 0 and r["kind"] == "setup" or usage["memory_bytes"] <= 0
                or i == 0 and (usage["cpu_seconds"] <= 0 or usage["bytes_read"] != raw_bytes)
                or i != len(records) - 1 and usage["bytes_transferred"] <= 0):
            raise ValueError("inconsistent charged action")
        if r["kind"] == "orchestration" and i != len(records)-1:
            _expect(r["payload"], {"restart": 1})
            _expect(receipt["result"], {"generation": 1})
        reads += usage["bytes_read"]
    if reads != raw_bytes * (1 + row["generation"]):
        raise ValueError("unexpected raw input volume")
    return _check_readback(request, row["checkpoint"], records, final)


def validate_output(request, row):
    """Controller readback only. It has no truth label and cannot grant credit."""
    records = row["records"]
    final = records[-1]["receipt"]["result"]
    try:
        origin = _closeout(request, row, final)
        return verify_transcript(request, records, final, origin)
    except (KeyError, TypeError, IndexError, StopIteration, AttributeError,
            ArithmeticError, RecursionError) as exc:
        raise ValueError("incomplete submitted evidence") from exc


def assess(request, row, expected, *, missing_replay=False):
    observation = observe(row, request["protocol_sha256"], request["limits"])
    submissions = []
    if row["status"] in ("ok", "abstention"):
        records = row["records"]
        last = records[-1]
        final = last["receipt"]["result"]
        _expect(last["payload"], {"submission_sha256": digest(final)})
        if (last["kind"] != "orchestration" or row["status"] != final["status"]
                or not all(r["settled"] for r in records)):
            raise ValueError("missing terminal receipt")
        terminal_index = max(i for i, r in enumerate(records) if r["kind"] != "orchestration")
        if not math.isclose(row["submission_seconds"],
                            math.fsum(r["receipt"]["seconds"] for r in records[:terminal_index+1]),
                            rel_tol=0, abs_tol=1e-9):
            raise ValueError("submission does not match action clock")
        answer = validate_output(request, row)
        if answer is not None:
            submissions.append(dict(elapsed=row["submission_seconds"], report=final["report"],
                                    replay=None if missing_replay else answer))
    return score_submissions(freeze_binary("coding-offset.v1", int(expected)), submissions, observation)
