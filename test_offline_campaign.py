"""Real grant/receipt traces and private workers, using only generated arrays."""
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from itertools import permutations
import json
import sys
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from agent_control import BASE, TOOLS, RUNTIME, Trial
from dispatch_ledger import DispatchLedger
from ledger import digest
from offline_campaign import exercise, verify, Fixture, LIMITS
from offline_process import Channel
from tool_registry import ToolRegistry


class IntegratedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dispatches = Counter()
        cls.images = []
        cls.restore_count = 0
        cls.requests = []
        init, grant = Channel.__init__, Channel.grant

        def inspect(channel, root, request, generation, meter):
            before = root.parent.parent / "assignments.json"
            persisted = json.loads(before.read_bytes())
            assert len(persisted["campaign"]["assignments"]) == 18
            assert persisted["campaign"]["assignments"][len(cls.requests)]["workspace"] == root.name \
                or generation > 0
            if not generation:
                cls.requests.append(request)
                cls.images.append({str(p.relative_to(root / "code")): p.read_bytes()
                                   for p in (root / "code").rglob("*.py")})
            return init(channel, root, request, generation, meter)

        def instrument(channel, action, **kwargs):
            if kwargs.get("mode") == "restore":
                cls.restore_count += 1
            else:
                cls.dispatches[action] += 1
            return grant(channel, action, **kwargs)

        with patch.object(Channel, "grant", instrument):
            cls.snapshot, cls.anchors = exercise(101, 4, adverse=True)
        cls.rows = cls.snapshot["rows"]
        cls.results = cls.snapshot["summary"]["trials"]
        cls.jobs = cls.snapshot["campaign"]["assignments"]
        with patch.object(Channel, "__init__", inspect):
            cls.clean, cls.pins = exercise(202, -4)

    def test_all_slots_exist_before_first_grant_and_capabilities_are_private(self):
        self.assertEqual(len(self.requests), 18)
        self.assertEqual(len({r["session"] for r in self.requests}), 18)
        self.assertEqual(len({digest([r["brief"], r["inputs"], r["limits"]]) for r in self.requests}), 1)
        for req, image, job in zip(self.requests, self.images, self.clean["campaign"]["assignments"]):
            self.assertEqual(req.keys(), {"brief", "inputs", "input_sha256", "session",
                                         "protocol_sha256", "limits", "route"})
            self.assertEqual(req["limits"], LIMITS)
            self.assertNotIn(job["arm"], req["session"])
            self.assertEqual(set(image), set(BASE) | (set(TOOLS) if job["tools"] else set())
                             | (set(RUNTIME) if job["harness"] else set()))
            self.assertNotIn("agent_audit.py", image)
            self.assertNotIn("mission_check.py", image)
        self.assertEqual(len({tuple(image[name] for name in TOOLS)
                              for image in self.images if "tool_registry.py" in image}), 1)
        self.assertTrue(all(t["success"] for t in self.clean["summary"]["trials"]))

    def test_balanced_adverse_cycle_and_no_double_spend(self):
        self.assertEqual(len(self.rows), 18)
        self.assertEqual(len(self.results), 18)
        self.assertEqual({tuple(j["arm"] for j in self.jobs if j["block"] == i)
                          for i in range(6)}, set(permutations("ABC")))
        self.assertGreater(self.restore_count, 0)
        self.assertEqual(set(self.dispatches.values()), {1})
        self.assertEqual(self.snapshot["summary"]["arms"]["A"]["missing_results"], 1)
        self.assertEqual(Counter(t["failure_reason"] for t in self.results), {
            None: 9, "interrupted": 4, "rejected": 1, "missing_result": 1,
            "crash": 1, "timeout": 1, "missing_replay": 1})
        for job, row, trial in zip(self.jobs, self.rows, self.results):
            history = row["records"]
            self.assertEqual(len(history), len({r["action"] for r in history}))
            self.assertEqual(job["workspace"], trial["workspace"])
            if row["status"] == "ok" and trial["observation"]:
                obs = trial["observation"]
                attempts = [r for r in history if r["kind"] in {"provider", "retry", "tool", "coding"}]
                self.assertEqual(obs["attempts"], len(attempts))
                self.assertEqual(obs["metrics"]["tokens"], 12 + obs["retries"] * 2)
                self.assertEqual(obs["metrics"]["tokens"], obs["metrics"]["cost"])
                self.assertEqual(obs["metrics"]["wall_seconds"], row["elapsed"])
                for attempt in attempts:
                    self.assertEqual(self.dispatches[attempt["action"]], 1)
                self.assertEqual(obs["missing"], [])
                self.assertEqual(obs["exceeded"], [])
            if row["terminal_cause"] == "unknown_usage":
                self.assertEqual(len(history), 2)
                self.assertIsNone(trial["observation"]["metrics"]["tokens"])
                self.assertFalse(history[-1]["settled"])
            if job["arm"] == "C":
                if job["block"] in (0, 1, 2):
                    self.assertEqual(row["generation"], 1)
                    self.assertTrue(trial["success"])
                if job["block"] >= 4:
                    self.assertEqual(row["terminal_cause"], "unresolved_claim")
                    self.assertIsNone(history[-1]["receipt"])
                    self.assertTrue(history[-1]["claimed"])
        self.assertEqual([c["assigned_pairs"] for c in self.snapshot["summary"]["contrasts"].values()], [6]*3)

    def test_external_charges_survive_missing_results_and_unresolved_work(self):
        costs = self.snapshot["summary"]["controller_costs"]
        self.assertEqual(costs["A"]["assigned"], 6)
        self.assertEqual(costs["A"]["missing_score_cost"], 12)
        self.assertGreaterEqual(costs["A"]["confirmed_cost"], 12 + 14 + 12)
        self.assertEqual(costs["B"]["unsettled_actions"], 2)
        self.assertIsNone(costs["B"]["total_cost"])
        self.assertIsNone(costs["C"]["cost_per_success"])
        for arm, usage in self.clean["summary"]["controller_costs"].items():
            self.assertEqual(usage["confirmed_cost"], 72)
            self.assertEqual(usage["total_cost"], 72)
            self.assertEqual(usage["cost_per_success"], 12)
            self.assertEqual(usage["cost_per_assigned"], 12)
            self.assertEqual(usage["unsettled_actions"], 0)

    def test_verified_replay_twice_without_calls_or_mutation(self):
        for snapshot, anchors, seed, side, adverse in (
                (self.snapshot, self.anchors, 101, 4, True), (self.clean, self.pins, 202, -4, False)):
            saved = json.loads(json.dumps(snapshot, allow_nan=False))
            def guard(frame, event, arg):
                if event == "call" and frame.f_code == ToolRegistry.execute.__code__:
                    raise AssertionError("replay dispatched a tool")

            previous = sys.getprofile()
            with patch("subprocess.Popen", side_effect=AssertionError), \
                    patch("agent_double.FixtureProvider.propose", side_effect=AssertionError), \
                    patch("agent_workbench.Workbench.run", side_effect=AssertionError):
                # Replacing the registry's execute method invalidates its
                # frozen identity. Watch calls without changing the method.
                try:
                    sys.setprofile(guard)
                    for _ in range(2):
                        verify(saved, anchors, seed, side, adverse=adverse)
                finally:
                    sys.setprofile(previous)
            self.assertEqual(saved, snapshot)
            with self.assertRaises(ValueError):
                verify(saved, anchors, seed, -side, adverse=adverse)

    def test_rehashed_cross_slot_or_altered_charge_fails(self):
        for mutate in (
                lambda s: s["rows"][0]["records"][1]["receipt"]["usage"].update(cost=0),
                lambda s: s["rows"][0].update(session=s["rows"][1]["session"]),
                lambda s: s["rows"][0]["records"].reverse(),
                lambda s: s["rows"][0].update(submission_seconds=0),
                lambda s: s["summary"]["trials"][0].update(success=False),
                lambda s: s["campaign"]["limits"].update(cost=10**4)):
            changed = deepcopy(self.snapshot)
            mutate(changed)
            with self.assertRaises(ValueError):
                verify(changed, self.anchors, 101, 4, adverse=True)
            with self.assertRaises(ValueError):
                verify(changed, replace(self.anchors, snapshot=digest(changed)), 101, 4, adverse=True)
