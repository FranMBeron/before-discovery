"""One serial slot. The journal owns dispatch authority, never the participant."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import executor_policy as policy
import executor_resources as resources
from ledger import digest

CODING = ("edit", "read", "test")
MEASURE = ("raw", "stack")
PLANNING = ("provider", "retry")
PROVIDER_CASES = ("unknown", "malformed", "crash", "alias", "fallback", "retry", "abstain")


def same(actual, expected):
    if digest(actual) != digest(expected):
        raise ValueError("evidence does not match frozen trial")


class Denied(ValueError):
    """A valid reservation does not fit within the remaining allowance."""


class Slot:
    """Fold durable receipts into a fresh participant, without repeating work."""

    def __init__(self, deps, protocol, job, raw, limits, home, scratch):
        self.deps, self.job, self.raw = deps, job, raw
        self.limits, self.home, self.protocol = limits, home, protocol
        self.history, self.samples, self.charges = [], [], []
        self.status = self.decision = self.edit = self.submission = None
        self.ready = False
        self.retry = None
        self.scenario = job["scenario"] if job["scenario"] in PROVIDER_CASES else None
        self.session = job["session"]
        self.harness = (policy.Harness(scratch / "c", self.session, protocol,
                                       job["input_sha256"], limits["tokens"])
                        if job["arm"] == "C" else None)

    def _context(self):
        view = dict(brief=policy.BRIEF, input_sha256=self.job["input_sha256"],
                    operations=policy.operations(self.job["tools"]), turn=len(self.history))
        if self.harness:
            plan = self.harness.reserve("plan")
            view.update(memory=plan["context"], remaining=plan["remaining"])
        else:
            view["history"] = deepcopy(self.history)
        return view

    def request(self):
        if self.status:
            raise ValueError("work after completion")
        planning = self.ready and self.decision is None
        spent = resources.total(self.charges)
        hold = resources.remaining(self.limits, spent)
        if planning:
            spec = self.deps.provider.identity()
            hold.update(tokens=spec["tokens"], cost=spec["cost"], data_bytes=65536)
            if (self.harness and not self.retry
                    and self.harness.runtime.remaining < self.harness.runtime.planning_tokens):
                raise Denied("C cannot reserve another turn")
        else:
            hold.update(tokens=0, cost=0, data_bytes=len(self.raw) + 65536)
        try:
            resources.admit(self.limits, spent, hold)
        except ValueError as exc:
            raise Denied(str(exc)) from exc
        if not self.ready:
            kind, payload = "setup", {"input_sha256": self.job["input_sha256"]}
        elif self.retry:
            kind, payload = "retry", self.retry["payload"]
        elif planning:
            kind, payload = "provider", self._context()
        else:
            if self.harness:
                self.harness.authorize(self.decision)
            op = self.decision["op"]
            kind = "coding" if op in CODING else "tool" if op in MEASURE else "control"
            payload = self.decision.copy()
        action = digest([self.protocol, self.session, len(self.charges), kind, payload])
        return dict(action=action, kind=kind, payload=payload, hold=hold,
                    retry_of=self.retry["action"] if self.retry else None)

    def invoke(self, request, cancel):
        kind, payload = request["kind"], request["payload"]
        if kind == "setup":
            return dict(data_bytes=self.deps.workspace.prepare(self.home, self.raw))
        self.check_home()
        if kind in PLANNING:
            return self.deps.provider.turn(
                request["action"], self.session, deepcopy(payload), choose=self.deps.mission.choose,
                scenario=self.scenario, retry=kind == "retry", cancel=cancel)
        if kind == "coding":
            return self.deps.workspace.perform(self.home, self.raw, payload, cancel=cancel)
        if kind == "tool":
            return self.deps.mission.observe(self.raw, payload)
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
        # A known overspend must survive restart and cannot buy another grant.
        resources.total([usage])
        overrun = any(value > request["hold"][key] for key, value in usage.items())
        kind, payload = request["kind"], request["payload"]
        if kind == "setup":
            same(result, dict(data_bytes=len(self.raw)))
            self.ready = True
        elif kind in PLANNING:
            self.deps.provider.validate(result, request["action"], self.session, payload)
            decision = result["decision"]
            tokens = result["tokens"] + (self.retry["tokens"] if self.retry else 0)
            try:
                policy.validate(decision, self.job["tools"])
                if self.retry and result["status"] == "transient":
                    raise ValueError("retry exhausted")
            except ValueError:
                if self.harness:
                    self.harness.reject(decision, tokens)
                self.status = "rejected"
            else:
                if result["status"] == "transient":
                    self.retry = dict(action=request["action"], payload=payload, tokens=tokens)
                else:
                    if self.harness:
                        self.harness.propose(decision, tokens)
                    if decision["op"] == "abstain":
                        self.status = "abstained"
                    self.decision = decision
                    self.retry = None
        else:
            op = payload["op"]
            if kind == "coding":
                same(result, self.deps.workspace.replay(self.raw, payload, self.edit))
                self.edit = result["value"]
            elif kind == "tool":
                if result["input_sha256"] != self.job["input_sha256"] or result["dx"] != payload["value"]:
                    raise ValueError("misbound measurement")
                self.samples.append(result)
            else:
                same(result, dict(accepted=True))
            if self.harness:
                self.harness.reconcile(result)
            self.history.append(dict(op=op, result=policy.summary(result)))
            self.decision = None
            if op == "submit":
                self.submission = payload
                self.status = "submitted"
            elif len(self.history) >= 12:
                self.status = "step_limit"
        self.charges.append(usage)
        if overrun:
            self.status = "budget_exhausted"

    def check_home(self, pending=None):
        if self.ready:
            edit = pending.get("value") if pending and pending.get("op") == "edit" else None
            self.deps.workspace.verify(self.home, self.raw, self.edit, pending=edit)
        elif self.home.exists():
            if pending is None:
                raise ValueError("unexpected workspace")
            self.deps.workspace.verify(self.home, self.raw)

    @property
    def probes(self):
        return [r["dx"] for r in self.samples]

    def outcome(self, status, overhead):
        usage = resources.total(self.charges + [overhead])
        return dict(status=status, observed=usage, overhead=overhead,
                    transcript=digest(self.history), submission=self.submission,
                    runtime=digest(self.harness.runtime.records) if self.harness else None)


def _restore(slot, journal):
    """Consume each settled receipt once in memory. Return outstanding work."""
    pending = None
    for row in journal.records:
        request = slot.request()
        same(request, row["request"])
        if row["stage"] != "settled":
            pending = row
            break
        slot.apply(request, row["receipt"])
    slot.check_home(pending["request"]["payload"] if pending and pending["stage"] != "prepared" else None)
    return pending


def _audit(slot, journal, pending):
    outcome = journal.outcome
    if not outcome:
        raise ValueError("missing slot outcome")
    status = outcome["status"]
    if status == "pending":
        if not pending or pending["stage"] not in ("claimed", "recorded"):
            raise ValueError("missing outstanding claim")
    elif status not in ("cancelled", "budget_exhausted"):
        if pending or status != slot.status or status is None:
            raise ValueError("incomplete trial")
        resources.admit(slot.limits, outcome["observed"], resources.total([]))
    same(outcome, slot.outcome(status, outcome["overhead"]))
    return slot


def drive(deps, protocol, job, raw, limits, home, journal, *, verify=False,
          cancel=None, checkpoint=lambda *args: None):
    """Reopen without worker calls for sealed trials, even after a lost ACK."""
    start = resources.sample()
    with TemporaryDirectory() as scratch:
        slot = Slot(deps, protocol, job, raw, limits, home, Path(scratch))
        return supervise(slot, journal, start, verify, cancel, checkpoint)


def supervise(slot, journal, start, verify, cancel, checkpoint):
    """Run a receipt-driven slot under the same serial reservation rules."""
    job, limits = slot.job, slot.limits
    def notify(stage, request):
        # Observation cannot rewrite an authorized operation or the assignment.
        checkpoint(stage, deepcopy(job), deepcopy(request))

    pending = _restore(slot, journal)
    if verify or journal.outcome is not None:
        return _audit(slot, journal, pending)

    def seal(status):
        overhead = resources.delta(clock)
        outcome = slot.outcome(status, overhead)
        if status != "pending":
            try:
                resources.admit(limits, outcome["observed"], resources.total([]))
            except ValueError:
                outcome["status"] = "budget_exhausted"
        journal.seal(outcome)
        return slot

    clock = start
    if pending:
        request = pending["request"]
        if pending["stage"] == "claimed":
            return seal("pending")
        if pending["stage"] == "recorded":
            slot.apply(request, pending["receipt"])
            slot.check_home()
            journal.settle()
            pending = None
    while not slot.status:
        spent = resources.total(slot.charges)
        deadline = resources.deadline(clock, resources.remaining(limits, spent), cancel)
        if deadline.is_set():
            return seal("cancelled" if deadline.reason == "cancelled" else "budget_exhausted")
        if not pending:
            try:
                request = slot.request()
            except Denied:
                return seal("budget_exhausted")
            if not journal.prepare(request):
                raise ValueError("duplicate reservation")
            notify("prepared", request)
        pending = None
        if deadline.is_set():
            return seal("cancelled" if deadline.reason == "cancelled" else "budget_exhausted")
        if not journal.claim():
            raise ValueError("duplicate dispatch")
        notify("claimed", request)
        try:
            if deadline.is_set():
                return seal("pending")
            # Keep grants and replies detached from mutable references held
            # by a dependency, including observers of its returned objects.
            result = deepcopy(slot.invoke(deepcopy(request), deadline))
        except (ValueError, OSError):
            # No trusted receipt. The amount spent cannot be inferred.
            return seal("pending")
        notify("returned", request)
        usage = resources.delta(clock, **slot.logical(request, result))
        clock = resources.sample()
        receipt = dict(action=request["action"], result=result, usage=usage)
        journal.record(receipt)
        notify("recorded", request)
        slot.apply(request, receipt)
        slot.check_home()
        journal.settle()
        notify("settled", request)
        if deadline.is_set():
            return seal("cancelled" if deadline.reason == "cancelled" else "budget_exhausted")
    slot.check_home()
    return seal(slot.status)
