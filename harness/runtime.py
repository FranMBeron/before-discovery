"""Serial C state machine. Only a newly returned request permits one invocation."""
from copy import deepcopy
from dataclasses import asdict, dataclass
import re
import json
from typing import Optional

from ledger import digest
from tool_registry import Registry
from .budget import ActionId
from .checkpoint import TrialStore
from .domain import Domain, fingerprint
from .jsonutil import check_json
from .memory import Memory
from .planning import Policy, validate_proposal


@dataclass(frozen=True)
class Request:
    action: ActionId
    kind: str
    _payload: dict
    tokens: int

    @property
    def payload(self):
        """Expose the authorized arguments without lending mutable state."""
        return deepcopy(self._payload)


class Runtime:
    """Rebuild from trusted worker receipts. Completion still requires external scoring."""

    def __init__(self, path, trial_id: str, protocol_sha256: str, registry: Registry,
                 token_limit: int, policy: Policy, *, domain: Optional[Domain] = None, resume=False):
        if (type(protocol_sha256) is not str or not re.fullmatch("[a-f0-9]{64}", protocol_sha256)
                or not int(protocol_sha256, 16) or type(policy) is not Policy):
            raise ValueError("expected a frozen protocol and policy")
        self._trial = trial_id
        self._registry = registry
        self._input = registry.input_sha256
        self._schema = registry.registry_sha256
        if (type(self._schema) is not str or not re.fullmatch("[a-f0-9]{64}", self._schema)
                or not int(self._schema, 16)):
            raise ValueError("invalid tool registry fingerprint")
        self._policy = policy
        self._limit = token_limit
        self._domain = domain if domain is not None else getattr(registry, "domain", None)
        self._contract = fingerprint(self._domain, registry)
        binding = digest(["runtime-v4", protocol_sha256, self._schema, self._contract, asdict(policy)])
        self._origin = digest([trial_id, binding, self._input, token_limit])
        factory = TrialStore.resume if resume else TrialStore.create
        self._store = factory(path, trial_id, binding, self._input, token_limit)
        self._restore()

    def _check_input(self):
        if (self._registry.input_sha256 != self._input
                or self._registry.registry_sha256 != self._schema
                or fingerprint(self._domain, self._registry) != self._contract):
            raise ValueError("registered inputs or tool schema changed during trial")

    def _restore(self):
        self._history = self._origin
        self._memory = Memory(self._origin)
        self._step = 0
        self._plan = None
        self._status = "ready"
        self._result = None
        self._reason = None
        remaining = self._limit
        for row in self._store.records:
            request = self._next(remaining)
            if (request is None or request.action.key != row["key"]
                    or request.tokens != row["tokens"]
                    or digest(request.payload) != digest(row["proposal"])):
                raise ValueError("invalid action history")
            if row["receipt"] is None:
                self._status = "prepared" if row.get("prepared") else "pending"
                self._request = request
                break
            remaining -= row["used"]
            self._apply(request, row["receipt"], remaining)
            self._history = digest([self._history, row])
        if self._status == "ready" and self._next(remaining) is None:
            self._status = "budget_exhausted"

    @property
    def status(self):
        return self._status

    @property
    def steps(self):
        return self._step

    @property
    def stop_reason(self):
        return self._reason

    @property
    def result(self):
        return deepcopy(self._result)

    @property
    def records(self):
        """Detached, trial-local action history for trusted receipt auditing."""
        return self._store.records

    @property
    def remaining(self):
        return self._store.remaining

    @property
    def planning_tokens(self):
        return self._policy.planning_tokens

    @property
    def context(self):
        return self._memory.context(self._policy.context_bytes)

    def _next(self, remaining) -> Optional[Request]:
        if self.status != "ready":
            return None
        if self._plan is None:
            kind = "plan"
            cost = self._policy.planning_tokens
            payload = {"input_sha256": self._input,
                       "context": self.context, "remaining": remaining}
        else:
            kind = "tool"
            cost = self._plan["max_tokens"]
            payload = deepcopy(self._plan)
        if remaining < cost:
            return None
        fingerprint = digest([self._history, kind, self._step, payload, cost])
        action = ActionId(self._trial, f"{kind}-{self._step}-{fingerprint}")
        return Request(action, kind, payload, cost)

    def reserve_next(self) -> Optional[Request]:
        self._check_input()
        request = self._next(self.remaining)
        if request and self._store.reserve(request.action, request.tokens, request.payload):
            self._status = "pending"
            return request
        return None

    def prepare_next(self) -> bool:
        """Persist work before dispatch. A prepared request is still unclaimed."""
        self._check_input()
        request = self._next(self.remaining)
        if request and self._store.prepare(request.action, request.tokens, request.payload):
            self._restore()
            return True
        return False

    def claim_prepared(self) -> Optional[Request]:
        self._check_input()
        if self.status == "prepared" and self._store.claim(self._request.action):
            self._status = "pending"
            return deepcopy(self._request)
        return None

    def execute_prepared(self) -> bool:
        """Run one registered local, token-free operation with a durable claim."""
        if self.status != "prepared" or self._request.kind != "tool":
            return False
        request = self.claim_prepared()
        if request is None:
            return False
        try:
            result = self._registry.execute(request.payload["name"], request.payload["arguments"])
        except ValueError:
            return self.reconcile(request.action, 0, {"failed": True})
        return self.reconcile(request.action, 0, {"result": result})

    def _apply(self, request, receipt, remaining):
        key = f"{request.kind}-{self._step}"
        if type(receipt) is not dict:
            raise ValueError("expected a receipt")
        failed = receipt.keys() == {"failed"} and receipt["failed"] is True
        if request.kind == "plan":
            if failed or (receipt.keys() == {"rejected_sha256"}
                          and type(receipt["rejected_sha256"]) is str
                          and re.fullmatch("[0-9a-f]{64}", receipt["rejected_sha256"])):
                self._status = "failed" if failed else "rejected"
                return
            if receipt.keys() != {"proposal"}:
                raise ValueError("expected a planning receipt")
            self._plan = validate_proposal(receipt["proposal"], self._registry,
                                           self._memory, remaining, domain=self._domain)
            if "abstain" in self._plan:
                self._status = "abstained"
                self._reason = self._plan["abstain"]
                return
            prediction = json.dumps(self._plan["prediction"], sort_keys=True, allow_nan=False)
            self._memory.hypothesize(key, prediction, self._plan["refs"])
            return

        if failed:
            self._memory.observe(key, "operation failed", receipt, failed=True)
            if self._plan["stop"] == "always":
                self._status = "failed"
        else:
            result = receipt.get("result")
            if receipt.keys() != {"result"} or type(result) is not dict:
                raise ValueError("invalid tool result")
            check_json(result)
            summary, match = self._domain.assess(self._plan, result)
            ref = self._memory.observe(key, summary, result)
            self._memory.resolve(f"plan-{self._step}", match, [ref])
            # Mandatory intermediate measurements resolve their hypothesis
            # without short-circuiting the rest of a bounded protocol.
            stop = self._plan["stop"]
            if stop == "always" or (stop == "match" and match):
                self._result = result
                self._status = "complete"
                self._reason = "prediction matched" if match else "unconditional stop"
        self._step += 1
        self._plan = None
        if self._step == self._policy.steps and self.status == "ready":
            self._status = "step_limit"

    def submit(self, action: ActionId, used: int, proposal: dict) -> bool:
        """Account for invalid provider replies without retaining arbitrary text."""
        self._check_input()
        if type(action) is not ActionId or not action.key.startswith("plan-"):
            raise ValueError("expected a planning request")
        rows = self._store.records
        try:
            check_json(proposal)
        except ValueError:
            # There is no JSON receipt to hash, but transport failures still cost tokens.
            return self.reconcile(action, used, {"failed": True})
        for row in rows:
            if row["key"] == action.key and row["receipt"] is not None:
                retry = ({"rejected_sha256": digest(proposal)} if "rejected_sha256" in row["receipt"]
                         else {"proposal": proposal})
                return self._store.close(action, used, retry)
        if self.status != "pending" or action.key != rows[-1]["key"]:
            raise ValueError("no matching pending planning request")
        if type(used) is not int or not 0 <= used <= self._store.reserved:
            raise ValueError("invalid planning usage")
        try:
            validated = validate_proposal(proposal, self._registry, self._memory,
                                          self.remaining + self._store.reserved - used,
                                          domain=self._domain)
        except ValueError:
            return self.reconcile(action, used, {"rejected_sha256": digest(proposal)})
        return self.reconcile(action, used, {"proposal": validated})

    def reconcile(self, action: ActionId, used: int, receipt: dict) -> bool:
        """Validate before committing. A lost acknowledgment can be replayed verbatim."""
        self._check_input()
        rows = self._store.records
        if (self.status != "pending" or type(action) is not ActionId
                or action.key != rows[-1]["key"]):
            return self._store.close(action, used, receipt)
        row = rows[-1]
        if type(used) is not int or not 0 <= used <= row["tokens"]:
            raise ValueError("invalid receipt usage")
        kind = "plan" if self._plan is None else "tool"
        request = Request(action, kind, row["proposal"], row["tokens"])
        try:
            self._apply(request, receipt, self.remaining + row["tokens"] - used)
            self._check_input()
            return self._store.close(action, used, receipt)
        finally:
            self._restore()
