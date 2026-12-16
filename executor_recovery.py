"""Controller-only, single-flight journal for the offline executor.

Only a fresh True from claim permits one invocation. The controller records
validated results and decides whether a receipt has enough evidence to settle.
Sealing never discards outstanding reservations. An anchor outside both local
copies detects replacement of either or both. Protecting the anchor itself
requires independent custody beyond the local single-user test environment.
"""
from contextlib import contextmanager
from copy import deepcopy
import fcntl
import os
from pathlib import Path

from harness.jsonutil import check_json
from ledger import _read_object, atomic_write, digest


def _object(value):
    if type(value) is not dict or not value:
        raise ValueError("expected a nonempty JSON object")
    check_json(value)
    return deepcopy(value)


def _request(value):
    value = _object(value)
    if (type(value.get("payload")) is not dict or
            any(type(value.get(k)) is not str or not value[k].strip()
                for k in ("action", "kind"))):
        raise ValueError("expected an action, kind and payload")
    return value


def _anchor(current, target=None):
    body = dict(current=current, target=target)
    return dict(body, sha256=digest(body))


class Journal:
    """One slot, one immutable binding and a serial list of action records.

    The ledger rename commits each transition. Before it, the anchor records
    the exact intended successor. Afterwards we publish the readable copy
    and clear the intent. A normal reopen never repairs a stale copy unless
    that specific interrupted publication is still in progress.
    """

    def __init__(self, path, binding, create=False):
        self.path = Path(path).absolute()
        self.head = self.path.with_name(self.path.name + ".ledger")
        self.anchor = self.path.parent / ".anchors" / self.path.name
        self._binding = _object(binding)
        if create:
            self.anchor.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
        with self._locked() as (folder, pins):
            if create:
                if any(os.path.lexists(p) for p in (self.path, self.head, self.anchor)):
                    raise FileExistsError(self.path)
                state = dict(schema="journal.v1", binding=self._binding, records=[], outcome=None)
                atomic_write(self.head, state)
                atomic_write(self.path, state)
                os.fsync(folder)
                atomic_write(self.anchor, _anchor(digest(state)))
                os.fsync(pins)
            self._state = self._read(folder, pins, opening=True)
            self._revision = digest(self._state)

    @contextmanager
    def _locked(self):
        # The controller may already hold a lock on the campaign directory.
        # Lock the stable anchors directory instead of replaceable files.
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        folder = os.open(self.path.parent, flags)
        try:
            pins = os.open(self.anchor.parent, flags)
            try:
                fcntl.flock(pins, fcntl.LOCK_EX)
                yield folder, pins
            finally:
                os.close(pins)
        finally:
            os.close(folder)

    def _read(self, folder, pins, *, opening=False):
        pin = _read_object(self.anchor)
        current, target = pin.get("current"), pin.get("target")
        if digest(pin) != digest(_anchor(current, target)):
            raise ValueError("invalid journal anchor")
        state = _read_object(self.head)
        head, projection = digest(state), digest(_read_object(self.path))
        if head not in (current, target) or projection not in (current, head):
            raise ValueError("journal rollback or altered evidence")
        if digest(state.get("binding")) != digest(self._binding):
            raise ValueError("journal belongs to another slot or freeze")
        if opening or target is not None:
            self._validate(state)
        if projection != head:
            # Both digests were pinned before the interrupted ledger rename.
            atomic_write(self.path, state)
            os.fsync(folder)
        if target is not None:
            # Before the rename no claim could have returned. After the
            # rename a lost acknowledgement leaves the claim pending.
            atomic_write(self.anchor, _anchor(head))
            os.fsync(pins)
        return state

    def _validate(self, state):
        """Replay the closed transition grammar before trusting a checkpoint."""
        if type(state.get("records")) is not list:
            raise ValueError("missing journal records")
        replay = dict(schema="journal.v1", binding=self._binding, records=[], outcome=None)
        for row in state["records"]:
            if type(row) is not dict:
                raise ValueError("invalid journal record")
            self._advance(replay, "prepare", _request(row.get("request")))
            stage = row.get("stage")
            if stage != "prepared":
                self._advance(replay, "claim", None)
            if stage in ("recorded", "settled"):
                self._advance(replay, "record", _object(row.get("receipt")))
            if stage == "settled":
                self._advance(replay, "settle", None)
        if state.get("outcome") is not None:
            self._advance(replay, "seal", _object(state["outcome"]))
        if digest(replay) != digest(state):
            raise ValueError("invalid journal history")

    @property
    def records(self):
        return deepcopy(self._state["records"])

    @property
    def outcome(self):
        return deepcopy(self._state["outcome"])

    def _update(self, operation, value=None):
        with self._locked() as (folder, pins):
            state = self._read(folder, pins)
            if digest(state) != self._revision:
                raise ValueError("stale journal writer, reopen before continuing")
            if not self._advance(state, operation, value):
                return False
            revision = digest(state)
            atomic_write(self.anchor, _anchor(self._revision, revision))
            os.fsync(pins)
            atomic_write(self.head, state)
            os.fsync(folder)
            atomic_write(self.path, state)
            os.fsync(folder)
            atomic_write(self.anchor, _anchor(revision))
            os.fsync(pins)
            self._state, self._revision = state, revision
            return True

    @staticmethod
    def _advance(state, operation, value):
        rows = state["records"]
        if state["outcome"] is not None:
            if operation == "seal" and digest(state["outcome"]) == digest(value):
                return False
            raise ValueError("journal already sealed")
        if operation == "seal":
            state["outcome"] = value
        elif operation == "prepare":
            for row in rows:
                if row["request"]["action"] == value["action"]:
                    if digest(row["request"]) != digest(value):
                        raise ValueError("changed reservation")
                    return False
            if rows and rows[-1]["stage"] != "settled":
                raise ValueError("unsettled reservation")
            rows.append(dict(request=value, receipt=None, stage="prepared"))
        elif not rows:
            raise ValueError("missing reservation")
        elif operation == "claim":
            if rows[-1]["stage"] != "prepared":
                return False
            rows[-1]["stage"] = "claimed"
        elif operation == "record":
            row = rows[-1]
            if "action" in value and value["action"] != row["request"]["action"]:
                raise ValueError("receipt for another action")
            if row["receipt"] is not None:
                if digest(value) != digest(row["receipt"]):
                    raise ValueError("changed receipt")
                return False
            if row["stage"] != "claimed":
                raise ValueError("receipt without a claim")
            row.update(receipt=value, stage="recorded")
        elif operation == "settle":
            if rows[-1]["stage"] == "settled":
                return False
            if rows[-1]["stage"] != "recorded":
                raise ValueError("settlement without a receipt")
            rows[-1]["stage"] = "settled"
        else:
            raise ValueError("unknown journal transition")
        return True

    def prepare(self, request):
        return self._update("prepare", _request(request))

    def claim(self):
        return self._update("claim")

    def record(self, receipt):
        return self._update("record", _object(receipt))

    def settle(self):
        return self._update("settle")

    def seal(self, outcome):
        return self._update("seal", _object(outcome))
