"""Offline Linux rehearsal with invented assignments, collector and custody."""
from copy import deepcopy
from itertools import permutations
import json
import unittest
from unittest.mock import patch

import deployment
from transport import Fixture
from executor_resources import LIMITS
from ledger import digest


def manifest():
    jobs = []
    for block, order in enumerate(permutations("ABC")):
        for arm in order:
            jobs.append(dict(session=f"session-{len(jobs)}", block=block, arm=arm, tools=arm != "A",
                             input_sha256=digest(["raw", block]), truth_sha256=digest(["hidden", block])))
    return dict(assignments=jobs, limits=LIMITS.copy(), provider=Fixture().identity())


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.plan = manifest()
        self.config = deployment.render(self.plan)
        self.records, self.pin = deployment.fixture(self.config)

    def check(self, now=110, *, repin=False):
        pin = deployment.commitment(self.config, self.records) if repin else self.pin
        return deployment.preflight(self.plan, self.config, self.records, expected_sha256=pin, now=now)

    def test_preserves_blocker_and_verifies_sealed_summary_after_json_round_trip(self):
        with patch("subprocess.Popen", side_effect=AssertionError), patch("socket.socket", side_effect=AssertionError):
            expected = self.check()
            self.assertFalse(expected["live_ready"])
            self.assertEqual(expected["checked"], 18)
            self.assertTrue(expected["evaluator_checked"])
            self.plan["deployment"] = expected
            saved = json.loads(json.dumps(self.plan, sort_keys=True))
            self.assertEqual(deployment.exercise(saved), expected)
            self.assertEqual(deployment.fixture(json.loads(json.dumps(self.config, sort_keys=True))),
                             (self.records, self.pin))
            self.assertFalse(deployment.preview()["rehearsal"]["live_ready"])
            saved["deployment"]["live_ready"] = True
            with self.assertRaises(ValueError):
                deployment.exercise(saved)

    def test_equal_participant_definitions_and_blind_evaluator(self):
        profiles = self.config["profiles"]
        self.assertEqual(len(profiles), 19)
        self.assertEqual(len({p["linux"]["host_uid"] for p in profiles.values()}), 19)
        self.assertEqual(len({p["linux"]["host_gid"] for p in profiles.values()}), 19)
        self.assertEqual(self.config["dependency_pins"], {
            "python": "3.9.6", "numpy": "1.26.4", "astropy": "6.0.1",
            "astropy-iers-data": "0.2026.3.16.0.53.33", "packaging": "26.3",
            "pyerfa": "2.0.1.5", "PyYAML": "6.0.3"})
        common, tools = set(), set()
        for job in self.plan["assignments"]:
            p = deepcopy(profiles[job["session"]])
            mounts = {m["destination"]: m for m in p.pop("immutable")}
            self.assertEqual(mounts["/input"]["sha256"], job["input_sha256"])
            expected = {"A": {"/input"}, "B": {"/input", "/tools"},
                        "C": {"/input", "/tools", "/harness"}}
            self.assertEqual(set(mounts), expected[job["arm"]])
            if "/tools" in mounts:
                tools.add(digest(mounts["/tools"]))
            self.assertNotIn(job["truth_sha256"], json.dumps(p))
            p["linux"].pop("host_uid")
            p["linux"].pop("host_gid")
            common.add(digest(p))
        self.assertEqual(len(common), 1)
        self.assertEqual(len(tools), 1)
        scorer = profiles["isolated-evaluator"]
        self.assertEqual({m["destination"] for m in scorer["immutable"]}, {"/blind", "/keys"})
        self.assertNotIn("session-", json.dumps(scorer))
        self.assertNotEqual(scorer["image_sha256"], profiles["session-0"]["image_sha256"])
        for p in profiles.values():
            self.assertTrue(p["readonly_rootfs"])
            self.assertEqual(p["linux"]["network"]["mode"], "none")
            self.assertEqual(p["process"]["capabilities"], [])
            self.assertEqual(p["linux"]["devices"], [])
            self.assertEqual(p["supervisor"]["limits"], LIMITS)
            self.assertEqual({m["destination"] for m in p["private"]},
                             {"/home/worker", "/cache", "/tmp", "/work"})
            self.assertTrue(all("ro" in m["options"] for m in p["immutable"]))

    def test_unpinned_inputs_settings_and_assignment_drift(self):
        for mutate in (
                lambda p: p["provider"].update(kind="unknown"),
                lambda p: p["provider"].pop("policy_sha256"),
                lambda p: p["provider"]["settings"].update(fallback=True),
                lambda p: p["provider"]["settings"].update(revision="gpt-6.3-astra"),
                lambda p: p["limits"].pop("cost"),
                lambda p: p["limits"].update(gpu_seconds=1),
                lambda p: p["assignments"].pop(),
                lambda p: p["assignments"][0].update(block=False),
                lambda p: p["assignments"][0].update(session="session-1"),
                lambda p: p["assignments"][0].update(session="isolated-evaluator"),
                lambda p: p["assignments"][0].update(tools=True),
                lambda p: p["assignments"][0].update(index=False),
                lambda p: p["assignments"][1].update(index=12),
                lambda p: p["assignments"][0].update(harness=True),
                lambda p: p["assignments"][0].update(workspace="session-1"),
                lambda p: p["assignments"][0].update(limits=dict(LIMITS, tokens=1)),
                lambda p: p["assignments"][1].update(input_sha256=digest("different")),
                lambda p: p["assignments"][2].update(truth_sha256=digest("different")),
                lambda p: p["assignments"][2].update(arm="B")):
            plan = deepcopy(self.plan)
            mutate(plan)
            with self.assertRaises(ValueError):
                deployment.render(plan)

    def test_rejects_exposed_keys_and_conflicting_labels_for_one_input(self):
        for pin in ("input_sha256", "truth_sha256"):
            for job in self.plan["assignments"][:3]:
                job["input_sha256"] = self.plan["assignments"][3][pin]
            with self.assertRaises(ValueError):
                deployment.render(self.plan)

    def test_custody_detects_well_formed_replacement_and_configuration_drift(self):
        self.records[0]["proof"]["boundary"]["mounts"]["cache"]["inode"] += 10
        with self.assertRaisesRegex(ValueError, "custody"):
            self.check()
        self.assertFalse(self.check(repin=True)["live_ready"])
        self.config["dependency_pins"]["numpy"] = "latest"
        with self.assertRaisesRegex(ValueError, "drift"):
            self.check(repin=True)

    def test_missing_reordered_or_stale_proofs(self):
        for now in (99, 160, True):
            with self.assertRaises(ValueError):
                self.check(now, repin=True)
        self.records.reverse()
        with self.assertRaises(ValueError):
            self.check(repin=True)
        self.records.reverse()
        self.records.pop()
        with self.assertRaises(ValueError):
            self.check(repin=True)

    def test_rejects_sharing_even_with_new_custody_pin(self):
        original = self.records
        for name in ("namespaces", "mounts", "uid", "cgroup"):
            with self.subTest(name=name):
                self.records = deepcopy(original)
                first, last = self.records[0]["proof"], self.records[-1]["proof"]
                if name == "cgroup":
                    last["quota"]["inode"] = first["quota"]["inode"]
                else:
                    last["boundary"][name] = first["boundary"][name]
                with self.assertRaises(ValueError):
                    self.check(repin=True)

    def test_rejects_policy_and_probe_mismatches_on_both_sides(self):
        original = self.records
        for index in (0, -1):
            for change in (
                    lambda p: p["readback"]["immutable"][0]["options"].remove("ro"),
                    lambda p: p["readback"]["immutable"].append(dict(destination="/other")),
                    lambda p: p["readback"]["linux"]["network"].update(interfaces=["eth0"]),
                    lambda p: p["readback"]["process"].update(capabilities=["unexpected"]),
                    lambda p: p["proof"]["boundary"]["mounts"]["home"].update(empty=False),
                    lambda p: p["proof"]["boundary"]["denied"].update(network=False),
                    lambda p: p["proof"]["boundary"]["denied"].pop("controller"),
                    lambda p: p["proof"]["boundary"].update(image_sha256=digest("wrong")),
                    lambda p: p["proof"]["boundary"].update(seccomp_sha256=digest("wrong")),
                    lambda p: p["proof"]["quota"]["cpu.max"].update(quota_us=2000),
                    lambda p: p["proof"]["quota"].update({"pids.max": 33}),
                    lambda p: p["proof"]["quota"].update({"memory.swap.max": 1}),
                    lambda p: p["proof"]["quota"].update(broker_sha256=digest("other")),
                    lambda p: p["proof"]["quota"].update(kill_group=False),
                    lambda p: p["proof"].update(simulated=False),
                    lambda p: p["trace"][-1].update(usage_known=False),
                    lambda p: p["trace"].pop()):
                self.records = deepcopy(original)
                change(self.records[index])
                with self.assertRaises(ValueError):
                    self.check(repin=True)
        self.records = deepcopy(original)
        self.records[-1]["trace"] = self.records[-2]["trace"]
        with self.assertRaisesRegex(ValueError, "overlapping"):
            self.check(repin=True)

    def test_raw_cgroup_and_probe_results_override_declarations(self):
        for index in (2, -1):
            record = self.records[index]
            original = record["kernel"]
            for key, value in (("cpu.max", "max 100000\n"), ("pids.max", "32 99"),
                               ("memory.max", "max"), ("memory.swap.max", False),
                               ("cgroup.events", "populated 1\nfrozen 0\n"),
                               ("network", dict(original["network"], ipv6="connected"))):
                with self.subTest(index=index, key=key), self.assertRaises(ValueError):
                    record["kernel"] = dict(original, **{key: value})
                    self.check(repin=True)
            for target in original["mounts"]:
                for change in (dict(write_error=None), dict(read_sha256=digest("altered"))):
                    with self.subTest(target=target, change=change), self.assertRaises(ValueError):
                        record["kernel"] = deepcopy(original)
                        record["kernel"]["mounts"][target].update(change)
                        self.check(repin=True)
            record["kernel"] = original


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        records, _ = deployment.fixture(deployment.render(manifest()))
        self.trace = records[0]["trace"]

    def test_every_ceiling_interrupts_and_requires_confirmed_teardown(self):
        for key, cap in LIMITS.items():
            row = dict(self.trace[1])
            limits = LIMITS.copy()
            if key == "wall_seconds":
                limits[key] = 1
                row["monotonic_ns"] = self.trace[0]["monotonic_ns"] + 10**9
            elif key in ("cpu_seconds", "gpu_seconds"):
                row[key[:3]+"_usec"] = max(1, cap*10**6)
            elif key == "memory_bytes":
                row["memory_peak"] = cap
            else:
                row[key] = cap
            danger = [self.trace[0], row]
            with self.subTest(key=key):
                self.assertEqual(deployment.supervise(danger, limits),
                                 dict(state="kill_group", reason=key))
                danger.append(dict(row, monotonic_ns=row["monotonic_ns"]+1, pids=0, kill_ack=True))
                self.assertEqual(deployment.supervise(danger, limits),
                                 dict(state="quarantined", reason=key))

    def test_watchdog_incidents_and_incomplete_samples(self):
        self.assertEqual(deployment.supervise(self.trace[:2], LIMITS)["state"], "incomplete")
        for field, value, reason in (
                ("monotonic_ns", self.trace[0]["monotonic_ns"]+10**9+1, "lost_watchdog"),
                ("cancelled", True, "cancelled"), ("usage_known", False, "unknown_usage"),
                ("memory_peak", 0, "missing_active_memory"), ("cpu_usec", 50000000, "impossible_cpu"),
                ("pids", 33, "cgroup_violation"), ("oom_kill", 1, "cgroup_violation")):
            incident = [self.trace[0], dict(self.trace[1], **{field: value})]
            self.assertEqual(deployment.supervise(incident, LIMITS), dict(state="kill_group", reason=reason))
        for mutate in (
                lambda t: t.clear(), lambda t: t[0].update(data_bytes=1),
                lambda t: t[1].update(kill_ack=True), lambda t: t[1].update(tokens=True),
                lambda t: t[1].pop("cost"), lambda t: t[2].update(cpu_usec=0),
                lambda t: t[2].update(monotonic_ns=t[1]["monotonic_ns"]),
                lambda t: t.append(dict(t[1], monotonic_ns=t[2]["monotonic_ns"]+1))):
            trace = deepcopy(self.trace)
            mutate(trace)
            with self.assertRaises(ValueError):
                deployment.supervise(trace, LIMITS)
