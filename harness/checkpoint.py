"""Durable, serial action accounting for one C trial on a local POSIX filesystem."""
from copy import deepcopy
import re

from ledger import DurableSnapshot, atomic_write, digest
from .budget import ActionId, TrialBudget
from .jsonutil import MAX_JSON_DEPTH, check_json


def _payload(value):
    if type(value) is not dict or not value:
        raise ValueError("expected a nonempty JSON object")
    try:
        check_json(value)
        return deepcopy(value)
    except RecursionError as exc:
        raise ValueError("invalid JSON payload") from exc


class _State:
    def __init__(self, trial_id, token_limit):
        self.budget = TrialBudget(trial_id, token_limit)
        self.rows = {}

    def reserve(self, action, tokens, proposal):
        pending = self.budget.reserved
        if not self.budget.reserve(action, tokens):
            if digest(self.rows[action.key]["proposal"]) != digest(proposal):
                raise ValueError("conflicting action proposal")
            return False
        if pending:
            raise ValueError("pending action requires reconciliation")
        action.key.encode("utf-8")
        self.rows[action.key] = dict(key=action.key, tokens=tokens, proposal=proposal,
                                     used=None, receipt=None)
        return True

    def close(self, action, used_tokens, receipt):
        self.budget.validate_owner(action)
        if self.rows.get(action.key, {}).get("prepared"):
            raise ValueError("claim prepared work before accepting a receipt")
        if not self.budget.close(action, used_tokens):
            if digest(self.rows[action.key]["receipt"]) != digest(receipt):
                raise ValueError("conflicting action receipt")
            return False
        self.rows[action.key].update(used=used_tokens, receipt=receipt)
        return True

    def prepare(self, action, tokens, proposal):
        if not self.reserve(action, tokens, proposal):
            return False
        self.rows[action.key]["prepared"] = True
        return True

    def claim(self, action):
        self.budget.validate_owner(action)
        row = self.rows.get(action.key)
        if not row or not row.get("prepared"):
            return False
        del row["prepared"]
        return True

    def replay(self, trial_id, rows):
        if type(rows) is not list:
            raise ValueError("expected checkpoint records")
        for row in rows:
            if type(row) is not dict or set(row) - {"prepared"} != {"key", "tokens", "proposal", "used", "receipt"}:
                raise ValueError("invalid checkpoint record")
            action = ActionId(trial_id, row["key"])
            if "prepared" in row and row["prepared"] is not True:
                raise ValueError("invalid dispatch state")
            reserve = self.prepare if "prepared" in row else self.reserve
            if not reserve(action, row["tokens"], _payload(row["proposal"])):
                raise ValueError("duplicate action in checkpoint")
            if row["used"] is not None or row["receipt"] is not None:
                self.close(action, row["used"], _payload(row["receipt"]))


def _advances(old, new):
    if old is None:
        return new.get("receipt") is None and new.get("used") is None
    if old.get("receipt") is not None:
        return False
    if old.get("prepared") is True:
        return digest(new) == digest({k: v for k, v in old.items() if k != "prepared"})
    return (new.get("receipt") is not None and type(new.get("used")) is int
            and digest(new) == digest(dict(old, receipt=new["receipt"], used=new["used"])))


class TrialStore:
    """Only a True return from reserve authorizes dispatch.

    Proposal and receipt are complete JSON objects validated by the caller's
    registry and memory policies. The checkpoint binds their exact content.
    Keep its independent ledger under trusted storage custody.
    """

    @classmethod
    def create(cls, path, trial_id, protocol_sha256, input_sha256, token_limit):
        return cls(path, trial_id, protocol_sha256, input_sha256, token_limit, create=True)

    @classmethod
    def resume(cls, path, trial_id, protocol_sha256, input_sha256, token_limit):
        return cls(path, trial_id, protocol_sha256, input_sha256, token_limit, create=False)

    def __init__(self, path, trial_id, protocol_sha256, input_sha256, token_limit, *, create):
        for sha in (protocol_sha256, input_sha256):
            if type(sha) is not str or not re.fullmatch(r"[0-9a-f]{64}", sha) or sha == "0" * 64:
                raise ValueError("expected a nonzero lowercase SHA-256 digest")
        self._snapshot = DurableSnapshot(path, _advances)
        self._previous = None
        self._binding = dict(schema=1, trial_id=trial_id, protocol_sha256=protocol_sha256,
                             input_sha256=input_sha256, token_limit=token_limit)
        self._state = _State(trial_id, token_limit)
        trial_id.encode("utf-8")
        with self._snapshot.locked(create=create) as fd:
            if create:
                self._save(fd, self._state)
            else:
                self._revision, rows = self._read(fd)
                self._state.replay(trial_id, rows)

    def _read(self, fd):
        body = self._snapshot.read(fd)
        self._previous = digest(body)
        # Each payload is wrapped by the checkpoint, records array and row.
        check_json(body, max_depth=MAX_JSON_DEPTH + 3)
        if type(body) is not dict or "records" not in body:
            raise ValueError("invalid checkpoint")
        revision = body.pop("sha256", None)
        if digest(body) != revision:
            raise ValueError("invalid checkpoint checksum")
        rows = body.pop("records")
        if digest(body) != digest(self._binding):
            raise ValueError("checkpoint schema or trial binding mismatch")
        return revision, rows

    def _save(self, fd, state):
        body = dict(self._binding, records=list(state.rows.values()))
        revision = digest(body)
        snapshot = dict(body, sha256=revision)
        self._snapshot.write(fd, snapshot, self._previous, commit=atomic_write)
        self._previous = digest(snapshot)
        self._state = state
        self._revision = revision

    def _update(self, operation, *args):
        with self._snapshot.locked() as fd:
            revision, _ = self._read(fd)
            if revision != self._revision:
                raise ValueError("stale checkpoint writer, resume before continuing")
            # Discard partial budget changes on validation or persistence failure.
            candidate = deepcopy(self._state)
            if not operation(candidate, *args):
                return False
            self._save(fd, candidate)
            return True

    def reserve(self, action: ActionId, tokens: int, proposal: dict) -> bool:
        return self._update(_State.reserve, action, tokens, _payload(proposal))

    def prepare(self, action: ActionId, tokens: int, proposal: dict) -> bool:
        """Hold tokens without authorizing work. Only claim can authorize this path."""
        return self._update(_State.prepare, action, tokens, _payload(proposal))

    def claim(self, action: ActionId) -> bool:
        return self._update(_State.claim, action)

    def close(self, action: ActionId, used_tokens: int, receipt: dict) -> bool:
        return self._update(_State.close, action, used_tokens, _payload(receipt))

    @property
    def records(self) -> list:
        return deepcopy(list(self._state.rows.values()))

    @property
    def remaining(self) -> int:
        return self._state.budget.remaining

    @property
    def spent(self) -> int:
        return self._state.budget.spent

    @property
    def reserved(self) -> int:
        return self._state.budget.reserved
