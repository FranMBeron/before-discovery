"""Inert Linux evidence and serial Mac/Linux fixture accounting tests."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

import executor_provider as provider
import executor_resources as meter
import executor_workspace as workspace
from ledger import digest


class ResourceTests(unittest.TestCase):
    def test_missing_and_overrun_block_admission(self):
        zero = meter.total([])
        caps = meter.LIMITS.copy()
        meter.admit(caps, zero, caps)
        for name in caps:
            with self.subTest(name=name):
                for index in range(3):
                    args = [caps.copy(), zero.copy(), zero.copy()]
                    args[index].pop(name)
                    with self.assertRaises(ValueError):
                        meter.admit(*args)
                for value in (None, True, -1, float("inf"), float("nan"), caps[name]+1):
                    with self.assertRaises(ValueError):
                        meter.admit(caps, zero, dict(zero, **{name: value}))
        with self.assertRaises(ValueError):
            meter.admit(caps, dict(zero, tokens=0.0), zero)
        with self.assertRaises(ValueError):
            meter.admit(caps, zero, dict(zero, extra=0))

    def test_peak_is_not_additive_and_fractional_overrun_cannot_vanish(self):
        a = dict(meter.total([]), cpu_seconds=0.1, tokens=2, memory_bytes=101)
        b = dict(meter.total([]), cpu_seconds=0.2, tokens=3, memory_bytes=98)
        both = meter.total([a, b])
        self.assertEqual(both, dict(a, tokens=5, cpu_seconds=0.3))
        left = meter.remaining(meter.LIMITS, both)
        self.assertEqual(left["memory_bytes"], meter.LIMITS["memory_bytes"])
        self.assertEqual(left["cpu_seconds"], 119.7)
        meter.admit(meter.LIMITS, both, left)
        with self.assertRaises(ValueError):
            meter.admit(meter.LIMITS, dict(both, cpu_seconds=1e-19), meter.LIMITS)
        with self.assertRaises(ValueError):
            meter.admit(meter.LIMITS, dict(both, cost=1e-19), meter.LIMITS)

    def test_local_children_and_independent_verification_interval(self):
        with TemporaryDirectory() as folder:
            root = Path(folder) / "workspace"
            start = meter.sample()
            volume = workspace.prepare(root, b"unseen")
            for op in ("edit", "test"):
                result = workspace.perform(root, b"unseen", dict(op=op, value=1 if op == "edit" else 0),
                                           cancel=meter.deadline(start, meter.LIMITS))
                volume += result["data_bytes"]
            receipt = provider.plan("action", "session", {}, dict(op="continue", value=0),
                                    cancel=meter.deadline(start, meter.LIMITS))
            usage = meter.delta(start, receipt["tokens"], receipt["cost"], volume+receipt["bytes"])
            self.assertGreater(meter.sample().children_cpu_ns, start.children_cpu_ns)
            self.assertTrue(result["passed"])
            self.assertGreater(usage["wall_seconds"], 0)
            self.assertGreater(usage["cpu_seconds"], 0)
            self.assertGreater(usage["memory_bytes"], 0)
            self.assertGreater(usage["data_bytes"], volume)
            self.assertEqual(usage["tokens"], 15)
            self.assertEqual(usage["cost"], 2)
            self.assertEqual(usage["gpu_seconds"], 0)
            meter.admit(meter.LIMITS, meter.total([]), usage)
            closed = digest(usage)
            verify = meter.sample()
            provider.validate(receipt, "action", "session", {})
            workspace.verify(root, b"unseen", 1)
            self.assertGreater(meter.delta(verify)["wall_seconds"], 0)
            self.assertEqual(closed, digest(usage))

    def test_clock_regression_and_cancellation(self):
        start = meter.Sample(5, 7, 9, 21)
        with patch.object(meter, "sample", return_value=meter.Sample(6, 8, 8, 22)):
            with self.assertRaises(ValueError):
                meter.delta(start)
        with patch.object(meter, "sample", return_value=meter.Sample(10**9 + 5, 10**9 + 7, 9, 22)):
            for name in ("cpu_seconds", "wall_seconds", "memory_bytes"):
                stop = meter.deadline(start, dict(meter.LIMITS, **{name: 1}))
                self.assertTrue(stop.is_set())
                self.assertEqual(stop.reason, name)
            cancel = Event()
            stop = meter.deadline(start, meter.LIMITS, cancel)
            self.assertFalse(stop.is_set())
            cancel.set()
            self.assertTrue(stop.is_set())
            cancel.clear()
            self.assertTrue(stop.is_set())
            self.assertEqual(stop.reason, "cancelled")
            with patch("subprocess.Popen", side_effect=AssertionError), self.assertRaises(ValueError):
                provider.plan("action", "session", {}, dict(op="continue", value=0), cancel=stop)


def evidence():
    spaces = ("user", "pid", "mnt", "net", "ipc", "uts", "cgroup")
    areas = ("root", "home", "scratch", "cache")
    probes = ("checkout", "history", "labels", "other_trials", "input_write",
              "network", "gpu", "privilege_escalation", "controller", "host_paths")
    boundary = dict(namespaces={k: i+1 for i, k in enumerate(spaces)},
                    host_namespaces={k: i+101 for i, k in enumerate(spaces)},
                    mounts={k: dict(device=10, inode=i+1, empty=True, private=True)
                            for i, k in enumerate(areas)},
                    denied=dict.fromkeys(probes, True), uid=1001,
                    seccomp_sha256=digest("filter"), network_policy_sha256=digest("deny"),
                    image_sha256=digest("fixture"))
    quota = {"version": 2, "inode": 123, "cpu.max": dict(quota_us=50000, period_us=100000),
             "memory.max": meter.LIMITS["memory_bytes"], "memory.swap.max": 0, "pids.max": 32,
             "initial": meter.total([]), "enforced": meter.LIMITS.copy(),
             "kill_group": True, "broker_sha256": digest("broker")}
    return dict(kind="linux.v1", simulated=True, protocol_sha256=digest("manifest"),
                session="private", input_sha256=digest("input"), observed_at=100,
                expires_at=160, boundary=boundary, quota=quota)


def expected(proof):
    return dict(expected_sha256=digest(proof), protocol_sha256=digest("manifest"),
                session="private", input_sha256=digest("input"), limits=meter.LIMITS.copy(), now=101)


class LinuxContractTests(unittest.TestCase):
    def test_valid_fixture_and_unauthenticated_claim_both_block_real_use(self):
        self.assertFalse(meter.preflight()["live_ready"])
        for simulated, message in ((True, "simulated"), (False, "authenticated")):
            proof = dict(evidence(), simulated=simulated)
            meter.validate_linux(proof, **expected(proof))
            result = meter.preflight(proof, **expected(proof))
            self.assertIs(result["live_ready"], False)
            self.assertIn(message, result["reason"])

    def test_independent_scope_pin_and_freshness_required(self):
        proof = evidence()
        for key, value in (("now", 99), ("now", 160), ("expected_sha256", digest("wrong")),
                           ("input_sha256", digest("wrong")), ("session", "other"),
                           ("protocol_sha256", digest("wrong"))):
            fields = dict(expected(proof), **{key: value})
            with self.subTest(field=key), self.assertRaises(ValueError):
                meter.validate_linux(proof, **fields)
            self.assertIn("invalid", meter.preflight(proof, **fields)["reason"])

    def test_even_rehashed_documents_require_kernel_controls_and_private_state(self):
        original = evidence()
        for path, value in (("boundary/namespaces/net", 104), ("boundary/uid", 0),
                            ("boundary/mounts/cache/inode", 1), ("boundary/mounts/home/empty", 1),
                            ("boundary/mounts/scratch/private", False), ("boundary/denied/labels", False),
                            ("quota/kill_group", False), ("quota/version", 1),
                            ("quota/initial/cost", 1), ("expires_at", 161),
                            ("quota/cpu.max/quota_us", "max"), ("quota/pids.max", 0),
                            ("quota/memory.max", meter.LIMITS["memory_bytes"]-1),
                            ("quota/memory.swap.max", 1)):
            proof = deepcopy(original)
            obj = proof
            keys = path.split("/")
            for part in keys[:-1]:
                obj = obj[part]
            obj[keys[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                meter.validate_linux(proof, **expected(proof))
        for key in meter.LIMITS:
            proof = evidence()
            proof["quota"]["enforced"][key] += 1
            with self.subTest(limit=key), self.assertRaises(ValueError):
                meter.validate_linux(proof, **expected(proof))
        for key in original["boundary"]["denied"]:
            proof = evidence()
            del proof["boundary"]["denied"][key]
            with self.subTest(probe=key), self.assertRaises(ValueError):
                meter.validate_linux(proof, **expected(proof))
