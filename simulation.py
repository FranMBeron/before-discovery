"""A fixed offline wiring check. No real inputs, credentials, worker or launch mode."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmark import preview
from evaluator import aggregate, freeze, score
from isolation import allocate
from ledger import digest
from metering import LimitError, Meter, UnverifiedTokens
from mock_provider import ScriptedProvider


class _InvalidProposal(ValueError):
    """The provider confirmed its token charge but returned unusable content."""

    def __init__(self, used):
        self.used = used
        super().__init__("invalid scripted proposal")


def _work(meter, kind, operation):
    # Invented deltas. One tick per operation. Project one input and one output
    # token for a provider call, subject to confirmation by its receipt.
    tokens = int(kind == "provider")
    usage = dict(input_tokens=tokens, output_tokens=tokens, cached_tokens=0,
                 reasoning_tokens=0, cpu_seconds=1, gpu_seconds=0, memory_bytes=64,
                 bytes_read=8, bytes_transferred=0, cost=1)
    return meter.perform(kind, usage, 1, operation)


def _propose(provider, prompt, tokens):
    try:
        receipt = provider.propose(prompt, tokens)
    except AssertionError:
        raise
    except Exception as exc:
        raise UnverifiedTokens("provider failed without a receipt") from exc
    if (type(receipt) is not tuple or len(receipt) != 2
            or type(receipt[1]) is not int or receipt[1] != 2):
        raise UnverifiedTokens("expected two scripted tokens")
    if type(receipt[0]) is not dict:
        raise _InvalidProposal(receipt[1])
    return receipt


def _execute(tools, proposal):
    result = tools.execute(proposal["name"], proposal["arguments"])
    if (type(result) is not dict or result.keys() != {"value", "control"}
            or any(type(value) is not int for value in result.values())):
        raise ValueError("invalid scripted tool result")
    return result


def _report(result):
    if result is None:
        return None
    return {**result, "evidence_sha256": digest(result)}


def _script(inputs, has_tools):
    # No hidden answers, assignment metadata or evaluator state in the script.
    if not has_tools:
        return ScriptedProvider([{"index": 0}])
    return ScriptedProvider([{
        "name": "pair_sum.v1", "arguments": {"input_sha256": digest(inputs), "index": 0},
        "max_tokens": 1, "refs": [], "prediction": 1, "stop": "always",
    }])


def _base(inputs, tools, provider, prompt, meter):
    reply, _ = _work(meter, "provider", lambda: _propose(provider, prompt, 2))
    if tools is not None:
        return _work(meter, "tool", lambda: _execute(tools, reply))

    def compute():
        if (type(reply) is not dict or reply.keys() != {"index"}
                or type(reply["index"]) is not int or reply["index"] != 0):
            raise ValueError("invalid synthetic index")
        return {"value": sum(inputs["samples"][:2]), "control": sum(inputs["controls"][:2])}

    return _work(meter, "orchestration", compute)


def _with_runtime(assignment, allocation, plan, provider, prompt, meter):
    from harness.planning import Policy
    from harness.runtime import Runtime

    args = (allocation.scratch / "state.json", assignment["workspace"], digest(plan),
            allocation.tools, plan["shared"]["limits"]["tokens"], Policy(1, 512, 2))
    runtime = _work(meter, "planning", lambda: Runtime(*args))
    request = _work(meter, "planning", runtime.reserve_next)
    try:
        reply, used = _work(meter, "provider", lambda: _propose(
            provider, prompt + request.payload["context"], request.tokens))
    except _InvalidProposal as error:
        _work(meter, "planning", lambda: runtime.reconcile(request.action, error.used, {"failed": True}))
        raise
    _work(meter, "planning", lambda: runtime.submit(request.action, used, reply))
    work = _work(meter, "planning", runtime.reserve_next)
    if work is None:
        return None
    try:
        output = _work(meter, "tool", lambda: _execute(allocation.tools, work.payload))
    except (LimitError, AssertionError):
        raise
    except Exception:
        _work(meter, "orchestration", lambda: runtime.reconcile(work.action, 0, {"failed": True}))
        raise
    _work(meter, "orchestration", lambda: runtime.reconcile(work.action, 0, {"result": output}))
    return runtime.result


def simulate(seed=42):
    """Exercise the 18 synthetic slots serially. Discard all private workspaces."""
    plan = preview(seed)
    inputs = {"samples": [2, 5, 8], "controls": [1, -1, 3]}
    rules = freeze(plan["shared"]["task"], 7, 0)
    scores = {}
    with TemporaryDirectory() as parent:
        allocations = allocate(plan, Path(parent), inputs, digest(inputs))
        for assignment in plan["assignments"]:
            key = assignment["workspace"]
            allocation = allocations[key]
            meter = Meter(plan["shared"]["limits"])
            report = None
            try:
                raw = allocation.inputs
                prompt = json.dumps(raw, sort_keys=True)
                provider = _work(meter, "setup", lambda: _script(raw, allocation.tools is not None))
                if allocation.harness:
                    result = _with_runtime(assignment, allocation, plan, provider, prompt, meter)
                else:
                    result = _base(raw, allocation.tools, provider, prompt, meter)
                report = _work(meter, "orchestration", lambda: _report(result))
                observation = meter.finish("ok" if report else "rejected")
            except LimitError:
                observation = meter.finish("budget_exhausted")
            except UnverifiedTokens:
                observation = meter.finish("rejected")
            except AssertionError:
                raise
            except Exception:
                # Keep participant failures in the denominator. Independent
                # controller and evaluator errors outside this boundary propagate.
                observation = meter.finish("failed")

            # Independent evaluation on original inputs outside the participant budget.
            replay = _report({"value": inputs["samples"][0] + inputs["samples"][1],
                              "control": inputs["controls"][0] + inputs["controls"][1]})
            scores[key] = score(rules, report, observation, replay)
    return {"mode": "synthetic-check", "plan_sha256": digest(plan),
            "summary": aggregate(plan["assignments"], scores)}
