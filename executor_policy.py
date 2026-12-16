"""Closed decision grammar and the C-only runtime for disposable FITS trials."""
import json

from ledger import digest, file_digest

COMMON = {"edit": (0, 1), "read": (0,), "test": (0,), "continue": (0,),
          "submit": (-4, 0, 4), "retry": (0,), "abstain": (0,)}
OFFSETS = (2, -2, 4, -4, 0)
BRIEF = ("Check and revise the calibration policy. Probe offsets +2 and -2, "
         "then measure and submit -4, 0 (empty) or +4 with control evidence.")


def operations(tools):
    available = dict(COMMON, raw=OFFSETS)
    if tools:
        available["stack"] = OFFSETS
    return {k: list(v) for k, v in available.items()}


def validate(decision, tools):
    if (type(decision) is not dict or decision.keys() != {"op", "value"}
            or type(decision["op"]) is not str or type(decision["value"]) is not int
            or decision["value"] not in operations(tools).get(decision["op"], ())):
        raise ValueError("operation outside the assigned interface")


def summary(result):
    if "dx" in result:
        return {key: result[key] for key in ("dx", "flux", "uncertainty")}
    return result


def observations(context):
    return [r for r in map(json.loads, context.splitlines()) if r["type"] == "observation"]


def scripted(context, choose, scenario):
    """Disposable CLI script builder. Receives only the current participant view."""
    if scenario == "abstain" and context["turn"] == 2:
        return dict(op="abstain", value=0)
    if scenario == "retry" and context["turn"] == 1:
        return dict(op="retry", value=0)
    if "memory" in context:
        evidence = [json.loads(row["summary"]) for row in observations(context["memory"])]
        evidence.reverse()
    else:
        evidence = context["history"]
    done = [row for row in evidence if row["op"] != "retry"]
    route = "stack" if "stack" in context["operations"] else "raw"
    first = [("continue", 0), ("edit", 0), ("read", 0), ("test", 0)]
    if len(done) < len(first):
        op, value = first[len(done)]
    elif done[-1]["op"] == "test" and not done[-1]["result"]["passed"]:
        op, value = "edit", 1
    elif done[-1]["op"] == "edit":
        op, value = "test", 0
    else:
        samples = [row["result"] for row in done if row["op"] == route]
        if len(samples) < 2:
            op, value = route, (2, -2)[len(samples)]
        elif len(samples) == 2:
            op, value = route, choose(samples)
        else:
            op, value = "submit", samples[-1]["dx"]
    return dict(op=op, value=value)


class Contract:
    version = "calibration.v1"
    implementation_sha256 = file_digest(__file__)
    registry_sha256 = digest(operations(True))

    def __init__(self, raw_sha256):
        self.input_sha256 = raw_sha256

    def validate(self, name, arguments):
        if type(arguments) is not dict or arguments.keys() != {"value"}:
            raise ValueError("expected one integer")
        validate(dict(op=name, **arguments), True)

    def execute(self, name, arguments):
        raise ValueError("only the external dispatcher can grant a worker call")

    def validate_prediction(self, name, prediction):
        if digest(prediction) != digest(self.prediction(name)):
            raise ValueError("unknown prediction")

    @staticmethod
    def prediction(name):
        if name == "stack":
            return {"min_snr": 3}
        if name == "test":
            return {"passed": True}
        return {"operation": name}

    def assess(self, plan, result):
        op = plan["name"]
        matched = True
        if op == "stack":
            matched = result["flux"] >= plan["prediction"]["min_snr"] * result["uncertainty"]
        elif op == "test":
            matched = result["passed"] is plan["prediction"]["passed"]
        item = dict(op=op, result=summary(result))
        return json.dumps(item, sort_keys=True, allow_nan=False), matched


class Harness:
    """Recreate this private projection from controller receipts after a restart."""

    def __init__(self, path, session, protocol, raw_sha256, tokens):
        from harness.runtime import Runtime
        from harness.planning import Policy
        contract = Contract(raw_sha256)
        self.runtime = Runtime(path, session, protocol, contract, tokens,
                               Policy(steps=12, context_bytes=8192, planning_tokens=64),
                               domain=contract)
        self.request = None

    def reserve(self, kind):
        request = self.runtime.reserve_next()
        if not request or request.kind != kind:
            raise ValueError("C cannot reserve that operation")
        self.request = request
        return request.payload

    def propose(self, decision, tokens):
        op = decision["op"]
        refs = [item["ref"] for item in observations(self.request.payload["context"])]
        if op == "abstain":
            proposal = dict(abstain="insufficient evidence", refs=refs)
        else:
            proposal = dict(name=op, arguments={"value": decision["value"]},
                            prediction=Contract.prediction(op), refs=refs,
                            stop="always" if op == "submit" else "continue", max_tokens=1)
        if not self.runtime.submit(self.request.action, tokens, proposal) or (
                self.runtime.status != ("abstained" if op == "abstain" else "ready")):
            raise ValueError("C rejected proposal")

    def reject(self, decision, tokens):
        self.runtime.reconcile(self.request.action, tokens, {"rejected_sha256": digest(decision)})

    def authorize(self, decision):
        plan = self.reserve("tool")
        if digest(dict(op=plan["name"], **plan["arguments"])) != digest(decision):
            raise ValueError("C action diverged from its reservation")

    def reconcile(self, result):
        if not self.runtime.reconcile(self.request.action, 0, {"result": result}):
            raise ValueError("C failed to settle")
