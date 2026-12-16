"""Trusted, single-use fixtures for the offline process controller."""
import json
from pathlib import Path
import sys
import time


def _run(request, record=None):
    from ledger import digest, file_digest
    from mock_provider import ScriptedProvider

    inputs = request["inputs"]
    input_hash = digest(inputs)
    if input_hash != request["input_sha256"]:
        raise ValueError("changed input")
    route = request["route"]
    ceiling = request["limits"]["tokens"]
    if route not in ("raw", "tools", "runtime") or ceiling < 2:
        raise ValueError("unsupported fixture request")

    tools = runtime = None
    if route in ("tools", "runtime"):
        from fixture_tools import SyntheticTools
        tools = SyntheticTools(inputs)
    if route == "runtime":
        from harness.runtime import Runtime
        from harness.planning import Policy
        runtime = Runtime(Path("scratch/state.json"), request["session"],
                          request["protocol_sha256"], tools, ceiling, Policy(1, 512, 2))
        plan = runtime.reserve_next()
        if plan is None or plan.kind != "plan" or plan.tokens != 2:
            raise ValueError("missing planning reservation")

    # All arms receive the same one-shot script and raw brief. Only C adds context.
    prompt = json.dumps({"brief": request["brief"], "inputs": inputs}, sort_keys=True)
    if runtime is not None:
        prompt += plan.payload["context"]
    provider = ScriptedProvider([{"index": 0}])
    reply, used = provider.propose(prompt, 2)
    if (type(used) is not int or used != 2 or type(reply) is not dict
            or digest(reply) != digest({"index": 0})):
        raise ValueError("invalid scripted receipt")
    if record:
        record("provider", reply, used)
    index = reply["index"]
    if tools is None:
        result = {"value": sum(inputs["samples"][index:index + 2]),
                  "control": sum(inputs["controls"][index:index + 2])}
    else:
        action = {"name": "pair_sum.v1", "arguments": {"input_sha256": input_hash, "index": index}}
        if runtime is not None:
            proposal = dict(action, refs=[], max_tokens=1, prediction=0, stop="always")
            runtime.submit(plan.action, used, proposal)
            work = runtime.reserve_next()
            if work is None or work.kind != "tool":
                raise ValueError("missing tool reservation")
            action = work.payload
        result = tools.execute(action["name"], action["arguments"])
        if runtime is not None:
            runtime.reconcile(work.action, 0, {"result": result})
            if runtime.status != "complete" or runtime.remaining != ceiling - used:
                raise ValueError("unreconciled fixture")
            result = runtime.result

    if record:
        record("coding" if tools is None else "tool", reply, 0)
    return {
        "request_sha256": digest(request), "simulated_tokens": used,
        "state_sha256": file_digest("scratch/state.json") if runtime is not None else None,
        "report": dict(result, evidence_sha256=digest(result)),
    }


def _main():
    started = time.monotonic()
    code = Path(__file__).resolve().parent
    if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode
            and code == Path.cwd() / "code"):
        raise ValueError("expected an isolated temporary worker copy")
    # Only the staged allowlist augments the isolated interpreter's standard library.
    sys.path.insert(0, str(code))
    data = sys.stdin.buffer.read(131073)
    if len(data) > 131072:
        raise ValueError("oversized fixture request")
    request = json.loads(data)
    from ledger import digest
    calls = []
    binding = digest(request)

    def record(kind, parameters, tokens):
        action = digest([binding, len(calls), kind, parameters])
        calls.append(dict(action=action, kind=kind, parameters=parameters, tokens=tokens,
                          elapsed=time.monotonic() - started))

    if request.get("task") == "sky-pair.v1":
        from sky_worker import run
        packet = run(request, record)
    elif "task" not in request:
        packet = _run(request, record)
    else:
        raise ValueError("unknown offline task")
    packet["calls"] = calls
    sys.stdout.buffer.write(json.dumps(packet, sort_keys=True, allow_nan=False).encode())


if __name__ == "__main__":
    _main()
