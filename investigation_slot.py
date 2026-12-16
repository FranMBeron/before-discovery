"""One open-ended offline investigation reconstructed from scoped receipts."""
from copy import deepcopy
import json

import autonomy
import executor_resources as meter
import transport
from executor_slot import Denied, PLANNING, PROVIDER_CASES, same, supervise
from harness.jsonutil import check_json
from ledger import digest


BRIEF = ("Estimate the horizontal displacement of the target recorded in this generated "
         "field, or report its absence. Cite supporting measurements. The public project "
         "must pass its checks at the submitted revision. You may stop or abstain.")
MAX_STEPS = 16
PROJECT = ("edit", "restore", "read", "test")
MEASURE = ("raw", "stack")
CONTROL = {"stop": "End the investigation", "abstain": "Decline to give an answer"}
TERMINAL = {"stop": "stopped", "abstain": "abstained", "submit": "submitted"}


def operations(deps, arm):
    registry = deps.workspace.schema()
    registry.update(deps.mission.schema(arm != "A"))
    for op, description in CONTROL.items():
        registry[op] = description + ". Supply reason and refs (possibly empty)."
    if arm == "C":
        registry.update(autonomy.schema())
    return registry


def _size(view):
    return len(json.dumps(view, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def _measurement(decision):
    return {k: v for k, v in decision.items() if k != "plan"}


class Investigation:
    def __init__(self, deps, protocol, job, raw, limits, home, provider_spec=None):
        self.deps, self.protocol, self.job = deps, protocol, job
        self.raw, self.limits, self.home = raw, limits, home
        self.session = job["session"]
        self.scenario = job["scenario"] if job["scenario"] in PROVIDER_CASES else None
        self.history, self.samples, self.charges = [], [], []
        self.observations = []
        self.ready = False
        self.status = self.submission = self.decision = self.retry = self.project = None
        self.memory = None
        self.harness = job["arm"] == "C"
        self.spec = deepcopy(deps.provider.identity() if provider_spec is None else provider_spec)
        transport.validate_identity(self.spec)
        if job["tools"] is not (job["arm"] != "A") or job["arm"] not in ("A", "B", "C"):
            raise ValueError("inconsistent tool grant")

    def _context(self, allowance):
        remaining = min(MAX_STEPS - len(self.history), allowance["tokens"] // self.spec["tokens"],
                        int(allowance["cost"] // self.spec["cost"]),
                        allowance["data_bytes"] // self.spec["bytes"])
        view = dict(brief=BRIEF, field=self.deps.mission.public(self.raw),
                    operations=operations(self.deps, self.job["arm"]),
                    project=self.deps.workspace.summary(self.project),
                    observations=[], turn=len(self.history), remaining=remaining)
        if self.harness:
            view["memory"] = autonomy.context(self.memory, remaining)
        # All earlier evidence remains citable by hash outside this recency window.
        for observation in reversed(self.observations):
            view["observations"].insert(0, observation)
            if _size(view) > self.spec["max_prompt_bytes"]:
                view["observations"].pop(0)
                break
        if _size(view) > self.spec["max_prompt_bytes"]:
            raise Denied("insufficient context")
        return view

    def request(self):
        if self.status:
            raise ValueError("closed investigation")
        spent = meter.total(self.charges)
        hold = meter.remaining(self.limits, spent)
        if not self.ready:
            kind, payload = "setup", dict(input_sha256=self.job["input_sha256"])
        elif self.retry:
            kind, payload = "retry", self.retry["payload"]
        elif self.decision is None:
            kind, payload = "provider", self._context(hold)
        else:
            payload = self.decision
            op = payload["op"]
            kind = "coding" if op in PROJECT else "tool" if op in MEASURE else "control"
        if kind in PLANNING:
            hold.update(tokens=self.spec["tokens"], cost=self.spec["cost"], data_bytes=self.spec["bytes"])
        else:
            hold.update(tokens=0, cost=0, data_bytes=0 if kind == "control" else len(self.raw) + 65536)
        try:
            meter.admit(self.limits, spent, hold)
        except ValueError as exc:
            raise Denied(str(exc)) from exc
        previous = self.retry["action"] if self.retry else None
        action = digest([self.protocol, self.session, len(self.charges), kind, payload, previous])
        return dict(action=action, kind=kind, payload=payload, retry_of=previous, hold=hold)

    def _validate(self, decision):
        check_json(decision)
        if type(decision) is not dict or type(decision.get("op")) is not str:
            raise ValueError("invalid proposal")
        op = decision["op"]
        if op in PROJECT:
            self.deps.workspace.replay(self.raw, decision, self.project)
        elif op in MEASURE or op == "submit":
            common = _measurement(decision) if self.harness and op in MEASURE else decision
            self.deps.mission.validate(common, tools=self.job["tools"])
        elif op in CONTROL:
            if (decision.keys() != {"op", "reason", "refs"} or type(decision["reason"]) is not str
                    or not decision["reason"].strip() or len(decision["reason"].encode()) > 256):
                raise ValueError("missing stopping reason")
        elif not self.harness or op != "abandon":
            raise ValueError("unregistered operation")
        if op in TERMINAL:
            refs = decision["refs"]
            available = {digest(row) for row in self.samples}
            if (type(refs) is not list or any(type(ref) is not str for ref in refs)
                    or len(set(refs)) != len(refs) or not available.issuperset(refs)):
                raise ValueError("invalid evidence citations")
        if self.harness:
            autonomy.validate(self.memory, decision)

    def _check_turn(self, request, result):
        transport.validate_receipt(self.spec, result, request["action"], self.session,
                                   request["payload"], scenario=self.scenario,
                                   retry_of=request["retry_of"])

    def invoke(self, request, cancel):
        kind, payload = request["kind"], request["payload"]
        if kind == "setup":
            return dict(data_bytes=self.deps.workspace.prepare(self.home, self.raw))
        self.check_home()
        if kind in PLANNING:
            same(self.deps.provider.identity(), self.spec)
            result = self.deps.provider.turn(request["action"], self.session, deepcopy(payload),
                                             scenario=self.scenario, retry_of=request["retry_of"],
                                             cancel=cancel)
            self._check_turn(request, result)
            return result
        if kind == "coding":
            return self.deps.workspace.perform(self.home, self.raw, payload, self.project, cancel)
        if kind == "tool":
            mission = self.deps.mission
            worker = mission.windows if payload["op"] == "raw" else mission.observe
            return worker(self.raw, _measurement(payload))
        return dict(accepted=True)

    def logical(self, request, result):
        if request["kind"] in PLANNING:
            return dict(tokens=result["tokens"], cost=result["cost"], data_bytes=result["bytes"])
        count = len(self.raw) if request["kind"] == "tool" else result.get("data_bytes", 0)
        return dict(tokens=0, cost=0, data_bytes=count)

    def apply(self, request, receipt):
        result, usage = receipt["result"], receipt["usage"]
        same(receipt, dict(action=request["action"], result=result, usage=usage))
        same(usage, dict(usage, **self.logical(request, result)))
        meter.total([usage])
        kind, payload = request["kind"], request["payload"]
        if kind == "setup":
            same(result, dict(data_bytes=len(self.raw)))
            self.ready = True
        elif kind in PLANNING:
            self._check_turn(request, result)
            if result["status"] == "transient":
                if self.retry:
                    self.status = "rejected"
                else:
                    self.retry = request
            else:
                self.retry = None
                try:
                    self._validate(result["decision"])
                except ValueError:
                    self.status = "rejected"
                else:
                    self.decision = result["decision"]
        else:
            op = payload["op"]
            if kind == "coding":
                same(result, self.deps.workspace.replay(self.raw, payload, self.project))
                self.project = result
            elif kind == "tool":
                # Independently remeasure even on failed or abandoned trials.
                decision = _measurement(payload)
                mission = self.deps.mission
                evidence = mission.replay(self.raw, decision)
                expected = mission.replay_windows(self.raw, decision) if op == "raw" else evidence
                same(result, expected)
                # Scoring receives only canonical measurements. A participant
                # that chose the raw route receives pixels and computes its own.
                self.samples.append(evidence)
                self.observations.append(result)
            else:
                same(result, dict(accepted=True))
            self.history.append(dict(op=op, result=result))
            self.decision = None
            self.status = TERMINAL.get(op)
            if op == "submit":
                self.submission = payload
            if self.harness:
                self.memory = autonomy.advance(self.memory, payload, evidence if kind == "tool" else None)
                if self.memory["status"] != "active":
                    self.status = self.memory["status"]
            if not self.status and len(self.history) >= MAX_STEPS:
                self.status = "step_limit"
        self.charges.append(usage)
        if any(value > request["hold"][key] for key, value in usage.items()):
            self.status = "budget_exhausted"

    def check_home(self, pending=None):
        if self.ready:
            write = pending if pending and pending.get("op") in PROJECT else None
            self.deps.workspace.verify(self.home, self.raw, self.project, pending=write)
        elif self.home.exists():
            if pending is None:
                raise ValueError("unexpected private allocation")
            self.deps.workspace.verify(self.home, self.raw)

    @property
    def probes(self):
        return [s["dx"] for obs in self.samples for s in obs["samples"]]

    def outcome(self, status, overhead):
        return dict(status=status, observed=meter.total(self.charges + [overhead]), overhead=overhead,
                    transcript=digest(self.history), submission=self.submission,
                    runtime=digest(self.memory) if self.harness else None)


def drive(deps, protocol, job, raw, limits, home, journal, *, verify=False,
          cancel=None, checkpoint=lambda *args: None, provider_spec=None):
    start = meter.sample()
    slot = Investigation(deps, protocol, job, raw, limits, home, provider_spec)
    return supervise(slot, journal, start, verify, cancel, checkpoint)
