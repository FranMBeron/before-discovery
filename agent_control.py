"""Grant and recover one generated offline trial. The ledger is never staged."""
import os
from pathlib import Path
import time

from agent_audit import validate_output
from controller import _check_workspace, _stage, _RUNTIME
from dispatch_ledger import DispatchLedger, LimitError
from ledger import digest, file_digest
from offline_process import Channel, Meter, encode, MAX_PACKET


BASE = ("agent_worker.py", "agent_session.py", "agent_workbench.py", "agent_double.py", "ledger.py")
TOOLS = ("synthetic_sky.py", "tool_registry.py")
RUNTIME = _RUNTIME + ("sky_task.py",)
FAULTS = {"prepared", "claimed", "lost", "recorded", "settled", "retry", "unknown",
          "omitted", "contaminated", "cancel", "timeout", "partial", "missing_replay"}


def files_for(job, image):
    arm = job["arm"]
    if (arm not in ("A", "B", "C") or job["tools"] is not (arm != "A")
            or job["harness"] is not (arm == "C")):
        raise ValueError("inconsistent slot")
    names = BASE + (TOOLS if job["tools"] else ()) + (RUNTIME if job["harness"] else ())
    return {name: image[name] for name in names}


def _private(root, evidence):
    parent = root.parent
    if (parent.is_symlink() or parent.stat().st_uid != os.getuid()
            or parent.stat().st_mode & 0o7777 != 0o700):
        raise ValueError("shared or substituted allocation parent")
    for key, expected in evidence["directories"].items():
        entry = root if key == "root" else root / key
        stat = entry.lstat()
        if (entry.is_symlink() or [stat.st_dev, stat.st_ino] != expected
                or stat.st_uid != os.getuid() or stat.st_mode & 0o7777 != 0o700):
            raise ValueError("private directory changed")


def action_id(session, index, kind, payload):
    return digest([session, index, kind, payload])


class _Stop(Exception):
    pass


class Trial:
    """Trusted controller for one slot. Only known offline faults are selectable."""

    def __init__(self, job, request, image, evidence, root, path, *, fault=None, cancel=None, position=6):
        if fault is not None and fault not in FAULTS:
            raise ValueError("unknown offline fault")
        if type(position) is not int or not 1 <= position <= 16:
            raise ValueError("invalid interruption point")
        self.position = position
        self.job, self.request, self.evidence = job, request, evidence
        self.files = files_for(job, image)
        self.root, self.fault = Path(root), fault
        self.session = evidence["session"]
        if (request.keys() != {"brief", "inputs", "input_sha256", "session",
                               "protocol_sha256", "limits", "route"}
                or self.session != request["session"] or digest(job) != evidence["assignment_sha256"]
                or request["route"] != {"A": "raw", "B": "tools", "C": "runtime"}[job["arm"]]):
            raise ValueError("foreign slot or permission")
        self.args = (path, self.session, request["protocol_sha256"], request["limits"])
        self.meter = Meter(request["limits"], cancel)
        self.input_size = len(encode(request))
        self.book = DispatchLedger(*self.args)
        self.channel = None
        self.generation = 0
        self.states = []
        self.submission = self.outcome = None

    def _start(self):
        _private(self.root, self.evidence)
        _check_workspace(self.root, self.files, states=self.states)
        self.channel = Channel(self.root, self.request, self.generation, self.meter)

    def _restore(self):
        """Kill the worker and reconstruct only acknowledged controller receipts."""
        self.channel.close()
        if self.job["harness"] and (self.root / "scratch" / f"state-{self.generation}.json").is_file():
            self.states.append(self.generation)
        self.generation += 1
        self.book = DispatchLedger(*self.args, resume=True)
        pending = self.book.pending
        if pending and pending["claimed"] and pending["kind"] != "orchestration":
            raise _Stop("unresolved_claim")
        self._start()
        for row in self.book.records:
            if row["kind"] in ("setup", "orchestration") or not row["settled"]:
                continue
            receipt = row["receipt"]
            if digest(row["payload"]) != digest(self.channel.intent["payload"]):
                raise ValueError("changed operation after reconstruction")
            result, _ = self.channel.grant(row["action"], mode="restore", result=receipt["result"])
            if digest(result) != digest(receipt["result"]):
                raise ValueError("replay disagrees with original result")

    def _reserve(self, kind, payload, *, raw=False, recovery=False):
        index = len(self.book.records)
        action = action_id(self.session, index, kind, payload)
        usage, seconds = self.meter.reserve(kind, self.input_size if raw or recovery else 0)
        if recovery:
            usage["bytes_transferred"] += MAX_PACKET * (2 * index + 1)
        if not self.book.reserve(action, kind, payload, usage, seconds):
            raise _Stop("duplicate_reservation")
        return action

    def _claim(self, action):
        self.meter.check()
        if not self.book.claim(action):
            raise _Stop("duplicate_claim")

    def _complete(self, action, kind, result, status="ok", *, unknown=False):
        usage, seconds = self.meter.delta(kind, unknown=unknown)
        receipt = self.book.record(action, result, usage, seconds, status)
        if not self.book.settle(receipt):
            if unknown:
                raise _Stop("unknown_usage")
            raise LimitError("action exceeded reservation")

    def _setup(self):
        action = self._reserve("setup", dict(request_sha256=digest(self.request)), raw=True)
        self._claim(action)
        _private(self.root, self.evidence)
        if self.fault == "contaminated":
            (self.root / "cache" / "foreign").touch(exist_ok=False)
        _stage(self.root, self.files, allocated=True)
        self._start()
        self._complete(action, "setup", dict(sources=sorted(self.files)))

    def _recover_charged(self):
        self.book = DispatchLedger(*self.args, resume=True)
        pending = self.book.pending
        if pending and not self.book.settle(pending["receipt"]):
            raise _Stop("unresolved_claim")
        action = self._reserve("orchestration", {"restart": 1}, recovery=True)
        self._claim(action)
        self._restore()
        self._complete(action, "orchestration", {"generation": self.generation})

    def _advance(self, retry):
        intent = self.channel.intent
        kind = "retry" if retry else intent["kind"]
        payload = intent["payload"]
        if (kind not in ("provider", "coding", "tool", "retry")
                or kind == "tool" and not self.job["tools"]
                or not self.job["harness"] and "claim" in payload):
            raise ValueError("invalid participant capability")
        if retry:
            prior = self.book.records[-1]
            if (intent["kind"] != "provider" or prior["kind"] != "provider"
                    or prior["receipt"]["status"] != "failed" or digest(prior["payload"]) != digest(payload)):
                raise ValueError("unrelated retry")
        # The default interruption point is the first measurement.
        index = len(self.book.records)
        fault = self.fault if index == self.position else None
        action = self._reserve(kind, payload, recovery=fault == "prepared")
        if fault == "prepared":
            binding = digest(intent)
            self._restore()
            if digest(self.channel.intent) != binding:
                raise ValueError("reconstructed intent differs from reserved work")
        self._claim(action)
        if fault == "claimed":
            self._restore()
        transient = index == 1 and self.fault == "retry"
        mode = {"cancel": "stall", "timeout": "stall", "partial": "partial"}.get(
            fault, "transient" if transient else "perform")
        result, status = self.channel.grant(action, mode=mode, cancel_partial=fault == "cancel")
        if fault == "lost":
            self._restore()
        if fault == "recorded":
            usage, seconds = self.meter.delta(kind)
            self.book.record(action, result, usage, seconds, status)
        else:
            self._complete(action, kind, result, status, unknown=index == 1 and self.fault == "unknown")
        if "kind" not in self.channel.intent:
            # A terminal reply precedes recovery and verification.
            self.submission = self.meter.billed_seconds
        if fault in ("recorded", "settled"):
            self._recover_charged()
        return transient

    def _run(self):
        self._setup()
        retry = False
        for _ in range(24):
            if "kind" not in self.channel.intent:
                break
            retry = self._advance(retry)
        else:
            raise ValueError("operation limit")
        final = self.channel.intent
        action = self._reserve("orchestration", dict(submission_sha256=digest(final)))
        self._claim(action)
        self.channel.close(complete=True)
        self._complete(action, "orchestration", final)
        self.outcome = final
        return final["status"], final.get("reason", "submitted")

    def run(self):
        try:
            status, cause = self._run()
        except _Stop as exc:
            status, cause = "interrupted", str(exc)
        except TimeoutError:
            status = "timeout"
            cause = "stalled_reply" if self.fault == "timeout" else "deadline"
        except InterruptedError:
            status, cause = "interrupted", "cancelled"
        except LimitError:
            status, cause = "budget_exhausted", "resource_limit"
        except (ValueError, KeyError, TypeError):
            status, cause = "rejected", "invalid_boundary"
        except (OSError, EOFError):
            status, cause = "crash", "worker_failure"
        finally:
            if self.channel:
                self.channel.close()
        sample = self.meter.sample()
        elapsed = sample[0]
        try:
            self.meter.check()
        except TimeoutError:
            status, cause = "timeout", "deadline"
        except LimitError:
            status, cause = "budget_exhausted", "resource_limit"
        except InterruptedError:
            status, cause = "interrupted", "cancelled"
        end = time.monotonic()
        verification_cpu = time.thread_time()
        checkpoint = None
        if self.outcome and status in ("ok", "abstention"):
            try:
                checkpoint = self._validate_private()
                validate_output(self.request, dict(records=self.book.records, checkpoint=checkpoint,
                                                   terminal_cause=cause, generation=self.generation,
                                                   status=status))
            except (ValueError, OSError, KeyError):
                status, cause = "rejected", "invalid_boundary"
        recovered = DispatchLedger(*self.args, resume=True)
        tail = self.meter.remainder(sample, recovered.records)
        # A projection write can fail *after* the independent ledger has
        # committed. Only the durable head can decide what was charged.
        if status in ("ok", "abstention") and digest(recovered.records) != digest(self.book.records):
            status, cause = "rejected", "changed_history"
        return dict(workspace=self.job["workspace"], session=self.session, status=status,
                    terminal_cause=cause, start=self.meter.start, deadline=self.meter.deadline,
                    generation=self.generation, records=recovered.records, elapsed=elapsed, tail=tail,
                    checkpoint=checkpoint, submission_seconds=self.submission if self.outcome else None,
                    verification=dict(wall_seconds=time.monotonic()-end,
                                      cpu_seconds=time.thread_time()-verification_cpu))

    def _validate_private(self):
        _private(self.root, self.evidence)
        states = self.states + [self.generation] if self.job["harness"] else ()
        _check_workspace(self.root, self.files, states=states)
        if not self.job["harness"]:
            if self.outcome["state_sha256"] is not None:
                raise ValueError("unexpected state")
            return None
        from harness.runtime import Runtime
        from harness.planning import Policy
        from sky_task import SkyDomain
        from synthetic_sky import sky_tools
        state = self.root / "scratch" / f"state-{self.generation}.json"
        if not 0 < state.stat().st_size <= 131072 or file_digest(state) != self.outcome["state_sha256"]:
            raise ValueError("unexpected checkpoint")
        ordinary_tokens = sum(r["receipt"]["usage"]["input_tokens"] + r["receipt"]["usage"]["output_tokens"]
                              for r in self.book.records if r["kind"] in ("provider", "retry")
                              and "claim" not in r["payload"])
        restored = Runtime(state, self.session, self.request["protocol_sha256"],
                           sky_tools(self.request["inputs"]), self.request["limits"]["tokens"] - ordinary_tokens,
                           Policy(4, 4096, 2), domain=SkyDomain(), resume=True)
        expected = "complete" if self.outcome["status"] == "ok" else "abstained"
        if restored.status != expected or file_digest(state) != self.outcome["state_sha256"]:
            raise ValueError("inconsistent checkpoint on readback")
        return state.read_text()
