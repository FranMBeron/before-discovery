"""Controller-only admissions and receipts for serial, trusted offline doubles.

Keep the entire ledger outside participant workspaces. Only the controller
records observed results. Settlement compares the original recorded envelope
even when the caller recomputes every public checksum. Public replay checks
consistency, not provenance. A matching external commitment remains required.
"""
from copy import deepcopy
from math import isfinite
import re

from ledger import DurableSnapshot, digest
from observer import CAMPAIGN_LIMITS, Observer, exact, reported


class LimitError(ValueError):
    """Requested work was not admitted."""


_KINDS = ("setup", "planning", "orchestration", "provider", "tool", "coding", "retry")
_REQUEST = ("action", "kind", "payload", "usage", "seconds")


def _detach(value, depth=64):
    if type(value) is str:
        value.encode("utf-8")
        return value
    if value is None or type(value) in (int, bool) or type(value) is float and isfinite(value):
        return value
    if depth and type(value) is list:
        return [_detach(item, depth - 1) for item in value]
    if depth and type(value) is dict and all(type(k) is str for k in value):
        return {_detach(k): _detach(v, depth - 1) for k, v in value.items()}
    raise ValueError("invalid or excessively nested JSON")


def _object(value, depth=64):
    if type(value) is not dict:
        raise ValueError("expected a JSON object")
    return _detach(value, depth)


def _id(value):
    if type(value) is not str or not value.strip():
        raise ValueError("expected a nonempty identifier")
    value.encode("utf-8")
    return value


def _binding(trial, protocol_sha256, limits):
    if (not re.fullmatch("[a-f0-9]{64}", _id(protocol_sha256)) or not int(protocol_sha256, 16)
            or type(limits) is not dict or limits.keys() != CAMPAIGN_LIMITS):
        raise ValueError("expected trial protocol digest and seven common ceilings")
    Observer(limits)
    return dict(schema="dispatch.v1", trial=_id(trial), protocol_sha256=protocol_sha256,
                limits=limits.copy())


def _request(action, kind, payload, usage, seconds):
    if type(kind) is not str or kind not in _KINDS:
        raise ValueError("invalid operation")
    return dict(action=_id(action), kind=kind, payload=_object(payload),
                usage=_object(usage), seconds=seconds)


def _receipt(binding, request, result, usage, seconds, status):
    body = dict(trial=binding["trial"], protocol_sha256=binding["protocol_sha256"],
                action=request["action"], kind=request["kind"],
                request_sha256=digest([binding, request]), result=_object(result),
                usage=_object(usage), seconds=seconds, status=status)
    return dict(body, sha256=digest(body))


def _metrics(limits, event):
    observer = Observer(limits)
    observer.record(event["kind"], event["seconds"], usage=event["usage"],
                    status=event.get("status", "ok"))
    return observer.summary()["metrics"]


def _covered(limits, request, receipt):
    projected = _metrics(limits, request)
    actual = _metrics(limits, receipt)
    return all(actual[name] is not None and actual[name] <= projected[name] for name in limits)


def _admit(observer, limits, elapsed, request):
    try:
        _metrics(limits, request)  # Validate the delta before adding to elapsed.
        duration = elapsed + exact(request["seconds"])
        if duration > exact(limits["wall_seconds"]):
            raise LimitError("excessive usage: wall_seconds")
        observer.record(request["kind"], reported(duration), usage=request["usage"])
        summary = observer.summary()
    except LimitError:
        raise
    except (ValueError, OverflowError) as exc:
        raise LimitError("invalid projected usage") from exc
    if not summary["within_limits"]:
        raise LimitError("missing or excessive usage: " +
                         ", ".join(summary["missing"] + summary["exceeded"]))


def replay(trial, protocol_sha256, limits, records, status=None):
    """Rebuild observer events from stored work. No callback or dispatch."""
    binding = _binding(trial, protocol_sha256, limits)
    if type(records) is not list:
        raise ValueError("expected serial records")
    observer = Observer(limits)
    elapsed = 0
    seen = set()
    pending = False
    for row in records:
        if (pending or type(row) is not dict
                or row.keys() != set(_REQUEST) | {"claimed", "receipt", "settled"}
                or type(row["claimed"]) is not bool or type(row["settled"]) is not bool):
            raise ValueError("invalid dispatch sequence")
        request = _request(*(row[k] for k in _REQUEST))
        action = request["action"]
        if action in seen:
            raise ValueError("duplicate action")
        seen.add(action)
        _admit(deepcopy(observer), limits, elapsed, request)
        pending = not row["settled"]
        receipt = row["receipt"]
        if receipt is None:
            if not pending:
                raise ValueError("settlement without a receipt")
            if row["claimed"]:
                observer.record(row["kind"], reported(elapsed), usage={}, status="interrupted")
            continue
        if (not row["claimed"] or type(receipt) is not dict
                or not {"result", "usage", "seconds", "status"} <= receipt.keys()):
            raise ValueError("receipt without valid claim")
        expected = _receipt(binding, request, receipt["result"], receipt["usage"],
                            receipt["seconds"], receipt["status"])
        if digest(receipt) != digest(expected):
            raise ValueError("incorrect receipt binding")
        if not _covered(limits, request, receipt) and not pending:
            raise ValueError("settled usage was not verified within the reservation")
        elapsed += exact(receipt["seconds"])
        observer.record(row["kind"], reported(elapsed), usage=receipt["usage"], status=receipt["status"])
    if status is not None:
        if pending and status == "ok":
            status = "interrupted"
        observer.record("finish", reported(elapsed), status=status)
    return observer.summary()


def _advances(old, new):
    if old is None:
        return (new.get("claimed") is False and new.get("settled") is False
                and new.get("receipt") is None)
    if old.get("settled") is not False:
        return False
    if old.get("claimed") is False:
        return digest(new) == digest(dict(old, claimed=True))
    if old.get("receipt") is None:
        return new.get("receipt") is not None and digest(new) == digest(dict(old, receipt=new["receipt"]))
    return digest(new) == digest(dict(old, settled=True))


class DispatchLedger:
    """Persist reserve, claim, observed result and settlement as distinct commits.

    Only a *fresh True* from claim authorizes one invocation. Lost responses
    remain pending with their full requested ceiling. Usage uses Observer
    deltas, seconds is the wall delta, and memory is a peak. Prefer integer
    monetary units. Unknown cached/reasoning subsets do not hide known totals.
    """

    def __init__(self, path, trial, protocol_sha256, limits, *, resume=False):
        self._binding = _binding(trial, protocol_sha256, limits)
        self._file = DurableSnapshot(path, _advances)
        with self._file.locked(create=not resume) as fd:
            if resume:
                snapshot = self._file.read(fd)
                if "records" not in snapshot:
                    raise ValueError("missing dispatch records")
                self._revision = digest(snapshot)
                self._records = snapshot.pop("records")
                if digest(snapshot) != digest(self._binding):
                    raise ValueError("wrong trial, protocol or ceilings")
                self.summary()
            else:
                self._revision = None
                self._write(fd, [])

    @property
    def records(self):
        return deepcopy(self._records)

    @property
    def pending(self):
        if self._records and not self._records[-1]["settled"]:
            return deepcopy(self._records[-1])
        return None

    def summary(self, status=None):
        return self._replay(self._records, status)

    def _replay(self, records, status=None):
        b = self._binding
        return replay(b["trial"], b["protocol_sha256"], b["limits"], records, status)

    def _write(self, fd, records):
        snapshot = dict(self._binding, records=records)
        self._file.write(fd, snapshot, self._revision)
        self._revision = digest(snapshot)
        self._records = records

    def _update(self, action, change):
        _id(action)
        with self._file.locked() as fd:
            snapshot = self._file.read(fd)
            if digest(snapshot) != self._revision:
                raise ValueError("stale ledger writer, resume first")
            rows = snapshot["records"]
            row = next((item for item in rows if item["action"] == action), None)
            changed, answer = change(rows, row)
            if changed:
                self._write(fd, rows)
            return deepcopy(answer)

    def reserve(self, action, kind, payload, usage, seconds):
        request = _request(action, kind, payload, usage, seconds)

        def prepare(rows, row):
            if row is not None:
                if digest(request) != digest({k: row[k] for k in _REQUEST}):
                    raise ValueError("conflicting reservation")
                return False, False
            if rows and not rows[-1]["settled"]:
                raise ValueError("prior action pending")
            # Prior rows are settled and were verified on write or resume.
            # Use the same Observer aggregation as replay to admit the delta.
            limits = self._binding["limits"]
            observer = Observer(limits)
            elapsed = 0
            for previous in rows:
                event = previous["receipt"]
                elapsed += exact(event["seconds"])
                observer.record(event["kind"], reported(elapsed), usage=event["usage"], status=event["status"])
            _admit(observer, limits, elapsed, request)
            rows.append(dict(request, claimed=False, receipt=None, settled=False))
            return True, True

        return self._update(action, prepare)

    def claim(self, action):
        def authorize(rows, row):
            if row is None:
                raise ValueError("unknown request")
            if row["claimed"]:
                return False, False
            row["claimed"] = True
            return True, True

        return self._update(action, authorize)

    def record(self, action, result, usage, seconds, status="ok"):
        """Trusted observer only. Do not pass through a participant's usage."""
        def capture(rows, row):
            if row is None or not row["claimed"]:
                raise ValueError("unclaimed action")
            receipt = _receipt(self._binding, {k: row[k] for k in _REQUEST},
                               result, usage, seconds, status)
            if row["receipt"] is not None:
                if digest(row["receipt"]) != digest(receipt):
                    raise ValueError("conflicting observation")
                return False, receipt
            row["receipt"] = receipt
            if not _covered(self._binding["limits"], row, receipt):
                # Keep malformed totals out of durable state without losing
                # the pending claim. Never equate missing cost with zero.
                self._replay(rows)
            return True, receipt

        return self._update(action, capture)

    def settle(self, receipt):
        """Only the exact independently stored observation can close a hold."""
        receipt = _object(receipt, depth=65)

        def reconcile(rows, row):
            if row is None or digest(row["receipt"]) != digest(receipt):
                raise ValueError("receipt not recorded by this observer")
            if row["settled"] or not _covered(self._binding["limits"], row, receipt):
                return False, False
            row["settled"] = True
            return True, True

        return self._update(receipt.get("action"), reconcile)
