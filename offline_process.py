"""Serial local agent channel with bounded messages and cumulative resource checks."""

import json
from math import fsum
import os
from pathlib import Path
import selectors
import subprocess
import sys
import time

from controller import _kill_group
from dispatch_ledger import LimitError
from ledger import digest
from observer import CAMPAIGN_LIMITS, Observer


MAX_PACKET = 16384


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


class Meter:
    """Counters spanning worker replacements within one assignment.

    Charge raw bytes read and same-host channel traffic. Local staging and
    checkpoint writes are orchestration, not data fetched from the task. CPU
    covers the controller thread and each worker, high-water RSS the workers.
    Only the trusted doubles expose complete synthetic token and price deltas.
    """
    def __init__(self, limits, cancel=None):
        if type(limits) is not dict or limits.keys() != CAMPAIGN_LIMITS:
            raise ValueError("expected all seven campaign ceilings")
        Observer(limits)
        self.limits, self.cancel = limits.copy(), cancel
        self.start = time.monotonic()
        self.deadline = self.start + limits["wall_seconds"]
        self._cpu = time.thread_time()
        self.completed = self.current = self.peak = 0
        self.read = self.traffic = 0
        self._billed = (0, 0, 0, 0)

    @property
    def billed_seconds(self):
        return self._billed[0]

    @property
    def bytes_left(self):
        return self.limits["data_bytes"] - self.read - self.traffic

    def observe(self, cpu, peak):
        if (type(cpu) not in (int, float) or not self.current <= cpu <= sys.float_info.max
                or type(peak) is not int or peak <= 0):
            raise ValueError("missing worker telemetry")
        self.current, self.peak = cpu, max(self.peak, peak)

    def close(self, usage):
        # Different counter resolutions must never refund a prior measurement.
        self.completed += max(self.current, usage.ru_utime + usage.ru_stime)
        self.current = 0
        self.peak = max(self.peak, usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024))

    def sample(self):
        return (time.monotonic() - self.start,
                time.thread_time() - self._cpu + self.completed + self.current,
                self.read, self.traffic)

    def check(self):
        if self.cancel and self.cancel():
            raise InterruptedError("cancelled")
        wall, cpu, read, sent = self.sample()
        limits = self.limits
        if wall >= limits["wall_seconds"]:
            raise TimeoutError("participant deadline expired")
        if (cpu >= limits["cpu_seconds"] or self.peak > limits["memory_bytes"]
                or read + sent > limits["data_bytes"]):
            raise LimitError("exhausted participant resources")

    @staticmethod
    def charge(kind):
        provider = int(kind in ("provider", "retry"))
        return dict(input_tokens=provider, output_tokens=provider,
                    cached_tokens=provider, reasoning_tokens=provider, cost=2 * provider,
                    gpu_seconds=0)

    def reserve(self, kind, input_size=0):
        if type(input_size) is not int or input_size < 0:
            raise ValueError("invalid input size")
        self.check()
        limits = self.limits
        wall, cpu, read, sent = self._billed
        # Hold the remaining execution time for this serial action. Keep a small
        # rounding margin. The grant carries a bounded request and response.
        return (dict(self.charge(kind),
                     cpu_seconds=(limits["cpu_seconds"] - cpu) * 0.999999,
                     memory_bytes=limits["memory_bytes"], bytes_read=input_size,
                     bytes_transferred=2 * MAX_PACKET),
                (limits["wall_seconds"] - wall) * 0.999999)

    def remainder(self, sample, records):
        """Reconcile through reaping against only receipts that survived a crash.

        The in-memory billing cursor can have advanced before a failed head
        write. A failed projection, conversely, leaves a durable receipt.
        """
        _, cpu, read, sent = sample
        usage = [r["receipt"]["usage"] for r in records if r["receipt"] is not None]
        cpu -= fsum(u["cpu_seconds"] for u in usage)
        read -= sum(u["bytes_read"] for u in usage)
        sent -= sum(u["bytes_transferred"] for u in usage)
        if cpu < -1e-9 or read < 0 or sent < 0:
            raise ValueError("receipts exceed measured resource use")
        return dict(self.charge("orchestration"), cpu_seconds=max(0., cpu),
                    memory_bytes=self.peak, bytes_read=read, bytes_transferred=sent)

    def delta(self, kind, *, unknown=False):
        sample = self.sample()
        wall, cpu, read, sent = [a - b for a, b in zip(sample, self._billed)]
        self._billed = sample
        usage = dict(self.charge(kind), cpu_seconds=cpu, memory_bytes=self.peak,
                     bytes_read=read, bytes_transferred=sent)
        if unknown:
            usage.update(input_tokens=None, output_tokens=None, cached_tokens=None,
                         reasoning_tokens=None, cost=None)
        return usage, wall


class Channel:
    """A fresh isolated interpreter per attempt. No inherited account or user paths."""
    def __init__(self, root, request, generation, meter):
        self.meter = meter
        self.process = None
        self.intent = None
        self._seen = set()
        data = encode(request)
        meter.check()
        if len(data) > 131072 or len(data) >= meter.bytes_left:
            raise LimitError("insufficient room for worker input and handshake")
        path = root / "request.json"
        with path.open("xb") as stream:
            stream.write(data)
        with path.open("rb") as source:
            path.unlink()
            meter.read += len(data)
            meter.check()
            env = dict(HOME=str(root / "home"), TMPDIR=str(root / "scratch"),
                       XDG_CACHE_HOME=str(root / "cache"))
            command = [str(Path(sys.executable).resolve()), "-I", "-S", "-B", "code/agent_worker.py",
                       str(source.fileno()), str(generation)]
            self.process = subprocess.Popen(
                command, cwd=root, env=env, pass_fds=(source.fileno(),), start_new_session=True,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        try:
            packet = self.receive()
            if (packet.keys() != {"intent"} or type(packet["intent"]) is not dict
                    or packet["intent"].keys() != {"kind", "payload"}
                    or packet["intent"]["kind"] != "provider"
                    or type(packet["intent"]["payload"]) is not dict):
                raise ValueError("invalid initial worker intent")
            self.intent = packet["intent"]
        except BaseException:
            self.close()
            raise

    def receive(self, *, stall=False, cancel_partial=False):
        buf = bytearray()
        partial_deadline = self.meter.deadline
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            while len(buf) < MAX_PACKET:
                self.meter.check()
                space = min(MAX_PACKET - len(buf), self.meter.bytes_left)
                if space <= 0:
                    raise LimitError("no remaining worker traffic allowance")
                if time.monotonic() >= partial_deadline:
                    raise TimeoutError("stalled reply")
                if not selector.select(min(0.05, max(0, partial_deadline - time.monotonic()))):
                    continue
                chunk = os.read(self.process.stdout.fileno(), space)
                if not chunk:
                    raise EOFError("incomplete worker response")
                self.meter.traffic += len(chunk)
                if not buf and stall:
                    # This injected fixture never terminates its first line.
                    # Time out the incomplete frame without changing other caps.
                    partial_deadline = min(partial_deadline, time.monotonic() + .05)
                    if cancel_partial:
                        raise InterruptedError("cancelled while reading partial reply")
                buf.extend(chunk)
                if b"\n" in chunk:
                    try:
                        packet = json.loads(buf)
                        canonical = encode(packet) + b"\n"
                    except RecursionError as exc:
                        raise ValueError("excessive worker response nesting") from exc
                    if (type(packet) is not dict or canonical != buf
                            or not {"cpu", "peak"} <= packet.keys()):
                        raise ValueError("malformed response")
                    self.meter.observe(packet.pop("cpu"), packet.pop("peak"))
                    self.meter.check()
                    return packet
        raise ValueError("worker exceeded packet bound")

    def grant(self, action, *, mode="perform", result=None, cancel_partial=False):
        if (type(action) is not str or not action.strip() or action in self._seen
                or mode not in ("perform", "transient", "restore", "partial", "stall")
                or (type(result) is not dict if mode == "restore" else result is not None)):
            raise ValueError("invalid or duplicate worker grant")
        grant = dict(mode=mode, action=action, intent=digest(self.intent))
        if mode == "restore":
            grant["result"] = result
        data = encode(grant) + b"\n"
        if len(data) > MAX_PACKET:
            raise ValueError("oversized grant")
        self.meter.check()
        if len(data) >= self.meter.bytes_left:
            raise LimitError("insufficient room for grant and reply")
        self._seen.add(action)
        # A stalled worker must not block cancellation on a full stdin pipe.
        with selectors.DefaultSelector() as selector:
            pipe = self.process.stdin
            os.set_blocking(pipe.fileno(), False)
            selector.register(pipe, selectors.EVENT_WRITE)
            while data:
                self.meter.check()
                if selector.select(min(0.05, max(0, self.meter.deadline - time.monotonic()))):
                    self.meter.check()
                    written = pipe.write(data)
                    if written is not None:
                        self.meter.traffic += written
                        data = data[written:]
        packet = self.receive(stall=mode == "stall", cancel_partial=cancel_partial)
        if (packet.keys() != {"action", "result", "intent", "status"} or packet["action"] != action
                or packet["status"] != ("failed" if mode == "transient" else "ok")
                or type(packet["result"]) is not dict or type(packet["intent"]) is not dict):
            raise ValueError("invalid reply binding")
        self.intent = packet["intent"]
        return packet["result"], packet["status"]

    def close(self, *, complete=False):
        child = self.process
        if child is None:
            return
        self.process = None
        try:
            if complete:
                while True:
                    self.meter.check()
                    pid, result, usage = os.wait4(child.pid, os.WNOHANG)
                    if pid:
                        child.returncode = os.waitstatus_to_exitcode(result)
                        self.meter.close(usage)
                        self.meter.check()
                        if child.returncode:
                            raise EOFError("failed worker exit")
                        # A trusted worker must terminate after the final
                        # packet. Reject trailing data and inherited writers.
                        os.set_blocking(child.stdout.fileno(), False)
                        extra = child.stdout.read(1)
                        if extra != b"":
                            self.meter.traffic += len(extra or b"")
                            raise ValueError("unexpected data or open worker output")
                        return
                    time.sleep(.001)
        finally:
            _kill_group(child)
            if child.returncode is None:
                _, result, usage = os.wait4(child.pid, 0)
                child.returncode = os.waitstatus_to_exitcode(result)
                self.meter.close(usage)
            child.stdin.close()
            child.stdout.close()
