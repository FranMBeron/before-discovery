"""One private participant. All provider, coding and tool calls need external grants."""
from copy import deepcopy
import json

from agent_double import FixtureProvider
from agent_workbench import Workbench
from ledger import digest


class AgentSession:
    def __init__(self, request, state):
        self.request = request = deepcopy(request)
        route, raw = request["route"], request["inputs"]
        if route not in ("raw", "tools", "runtime") or digest(raw) != request["input_sha256"]:
            raise ValueError("invalid participant binding")
        self.provider = FixtureProvider()
        self.coding = Workbench(raw)
        self.tools = self.runtime = None
        if route in ("tools", "runtime"):
            from synthetic_sky import sky_tools
            self.tools = sky_tools(raw)
        self._state = state
        self._available = request["limits"]["tokens"]
        self._loop = self._steps()
        self._intent = None
        self._executed = False

    def start(self):
        if self._intent is not None:
            raise ValueError("session already started")
        return self.apply(None)

    def apply(self, result):
        """Advance from a controller receipt, including on transcript reconstruction."""
        if self._intent is not None:
            if "kind" not in self._intent or type(result) is not dict:
                raise ValueError("unexpected result")
            self._executed = False
            if self._intent["kind"] == "provider":
                self._available -= 2
                if result == {"failed": True}:
                    if self.runtime or self._intent["payload"]["prompt"]["phase"] != "edit":
                        raise ValueError("unexpected transient failure")
                    return deepcopy(self._intent)
        try:
            kind, payload = self._loop.send(deepcopy(result))
            self._intent = dict(kind=kind, payload=payload)
        except StopIteration as done:
            self._intent = done.value
        return deepcopy(self._intent)

    def execute(self):
        if self._executed or not self._intent or "kind" not in self._intent:
            raise ValueError("no fresh operation")
        self._executed = True
        kind, payload = self._intent["kind"], self._intent["payload"]
        if kind == "provider":
            result, used = self.provider.propose(json.dumps(payload["prompt"], sort_keys=True), 2)
            if type(used) is not int or used != 2:
                raise ValueError("unverified double usage")
            return result
        if kind == "tool" and self.tools is not None:
            return self.tools.execute(payload["name"], payload["arguments"])
        if kind == "coding":
            return self.coding.run(payload)
        raise ValueError("unavailable capability")

    def _prompt(self, phase, **fields):
        return dict(prompt=dict(phase=phase, brief=self.request["brief"],
                                input_sha256=self.request["input_sha256"], **fields))

    def _claim(self, kind):
        if not self.runtime.prepare_next():
            raise ValueError("no internal reservation")
        request = self.runtime.claim_prepared()
        if not request or request.kind != kind:
            raise ValueError("failed internal claim")
        return request

    def _steps(self):
        edit = yield "provider", self._prompt("edit")
        if edit.get("op") != "write":
            raise ValueError("expected a workbench edit")
        confirmation = yield "coding", edit
        self.coding.restore(edit, confirmation)
        test = yield "provider", self._prompt("test", **confirmation)
        if test.get("op") != "test":
            raise ValueError("expected a program test")
        checked = yield "coding", test
        if checked != {"value": 3.}:
            raise ValueError("fixture program failed its unit test")

        if self.request["route"] == "runtime":
            from harness.planning import Policy
            from harness.runtime import Runtime
            from sky_task import SkyDomain
            if self._available < 2:
                return dict(status="budget_exhausted", reason="planning_reservation")
            self.runtime = Runtime(self._state, self.request["session"], self.request["protocol_sha256"],
                                   self.tools, self._available, Policy(4, 4096, 2), domain=SkyDomain())

        samples = []
        for step in range(4):
            prompt = self._prompt("plan", tools=self.tools is not None, steps=step)
            if self.runtime:
                if self.runtime.status == "budget_exhausted":
                    return dict(status="budget_exhausted", reason="planning_reservation")
                plan = self._claim("plan")
                prompt.update(claim=plan.action.key)
                prompt["prompt"]["context"] = plan.payload["context"]
            else:
                prompt["prompt"]["samples"] = deepcopy(samples)
            proposal = yield "provider", prompt
            if self.runtime:
                self.runtime.submit(plan.action, 2, proposal)
                if self.runtime.status == "rejected" and self._available < 1:
                    return dict(status="budget_exhausted", reason="tool_reservation")
                if self.runtime.status == "rejected":
                    raise ValueError("invalid runtime proposal")
            if "abstain" in proposal:
                if (proposal.keys() != {"abstain", "refs"} or type(proposal["abstain"]) is not str
                        or not proposal["abstain"].strip() or not self.runtime and proposal["refs"] != []):
                    raise ValueError("malformed abstention")
                return dict(status="abstention", reason=proposal["abstain"])
            if self.tools:
                if proposal.get("name") != "stack.v1" or proposal.keys() != {
                        "name", "arguments", "max_tokens", "stop", "prediction", "refs"}:
                    raise ValueError("unexpected domain proposal")
                self.tools.validate(proposal["name"], proposal["arguments"])
                payload = dict(name=proposal["name"], arguments=proposal["arguments"])
                if self.runtime:
                    work = self._claim("tool")
                    if digest(work.payload) != digest(proposal):
                        raise ValueError("claim mismatch")
                    payload["claim"] = work.action.key
                measurement = yield "tool", payload
                if self.runtime:
                    self.runtime.reconcile(work.action, 0, {"result": measurement})
                dx = proposal["arguments"]["dx"]
            else:
                if proposal.get("op") != "reduce":
                    raise ValueError("expected a coding operation")
                measurement = yield "coding", proposal
                dx = proposal["boxes"][0][0] - 9
            checked = yield "coding", dict(op="test", values=[measurement["flux"], measurement["uncertainty"]])
            samples.append(dict(dx=dx, snr=checked["value"]))

        if self.runtime and self.runtime.status != "complete":
            raise ValueError("C failed to close its decision history")
        flags = dict(value=int(samples[-1]["snr"] >= 15), control=int(samples[0]["snr"] >= 15))
        return dict(status="ok", report=dict(flags, evidence_sha256=digest(flags)))
