"""Measured-cycle replay across cleanup faults and inconsistent telemetry."""
from contextlib import contextmanager
from copy import deepcopy
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import controller
from evaluator import aggregate, score
from ledger import digest
from observer import Observer


class MeasuredFaultTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clean = controller.measured_cycle()

    def test_cleanup_crash_preserves_received_work_and_still_replays(self):
        index = next(i for i, row in enumerate(self.clean["rows"]) if row["arm"] == "C")
        slots = iter(range(18))

        @contextmanager
        def cleanup_fault():
            slot = next(slots)
            with TemporaryDirectory() as directory:
                yield directory
            if slot == index:
                raise OSError("invented cleanup failure")

        with patch("controller.TemporaryDirectory", side_effect=cleanup_fault):
            cycle = controller.measured_cycle()
        row = cycle["rows"][index]
        self.assertEqual(row["status"], "crash")
        self.assertEqual(row["report"], self.clean["rows"][index]["report"])
        self.assertEqual(row["simulated_tokens"], 2)
        self.assertIsNotNone(row["state_sha256"])
        trial = cycle["summary"]["trials"][index]
        self.assertEqual(trial["failure_reason"], "crash")
        self.assertIs(trial["success"], False)
        self.assertIs(trial["replay_success"], True)
        self.assertEqual(trial["observation"]["attempts"], 2)
        self.assertEqual(trial["observation"]["metrics"]["cpu_seconds"],
                         row["worker_cpu_seconds"] + row["controller_cpu_seconds"])
        self.assertIsNone(controller.verify_measured(json.loads(json.dumps(cycle))))

    def test_distinct_sessions_cannot_share_checkpoint_bytes(self):
        cycle = deepcopy(self.clean)
        first, second, *_ = [row for row in cycle["rows"] if row["arm"] == "C"]
        self.assertNotEqual(first["session"], second["session"])
        self.assertNotEqual(first["state_sha256"], second["state_sha256"])
        second["state_sha256"] = first["state_sha256"]
        packet = {k: second[k] for k in ("request_sha256", "simulated_tokens", "report", "state_sha256", "calls")}
        second["receipt_sha256"] = digest([second["workspace"], packet])
        cycle["rows_sha256"] = digest(cycle["rows"])
        with self.assertRaisesRegex(ValueError, "checkpoint reused"):
            controller.verify_measured(cycle)

    def test_recomputed_summary_cannot_hide_impossible_status(self):
        plan, _, common, _, rules, replay = controller._fixture(42)
        no_receipt = dict(calls=[], report=None, simulated_tokens=None, state_sha256=None, receipt_sha256=None)
        no_dispatch = dict(no_receipt, dispatched=False, worker_cpu_seconds=0.0)
        for change in (
            dict(no_receipt, status="budget_exhausted"),
            dict(no_dispatch, status="budget_exhausted"),
            dict(no_dispatch, status="timeout"),
            dict(wall_seconds=0.0),
        ):
            with self.subTest(change=change):
                cycle = deepcopy(self.clean)
                target = cycle["rows"][0]
                target.update(change)
                if not target["dispatched"]:
                    target["setup_seconds"] = target["wall_seconds"]
                if target["status"] != "ok":
                    target["terminal_cause"] = target["status"]
                if target["wall_seconds"] == 0:
                    # Forge the new timestamps too, so the neutral observer
                    # accepts their order and the replay boundary is tested.
                    target["setup_seconds"] = 0
                    for call in target["calls"]:
                        call["elapsed"] = 0
                    packet = {k: target[k] for k in ("request_sha256", "simulated_tokens",
                                                     "report", "state_sha256", "calls")}
                    target["receipt_sha256"] = digest([target["workspace"], packet])
                cycle["rows_sha256"] = digest(cycle["rows"])
                scores = {}
                for row in cycle["rows"]:
                    observation = controller._observe(Observer(common["limits"]), row)
                    self.assertEqual(observation["exceeded"], [])
                    scores[row["workspace"]] = score(rules, row["report"], observation, replay)
                cycle["summary"] = aggregate(plan["assignments"], scores)
                with self.assertRaises(ValueError):
                    controller.verify_measured(cycle)

    def test_preparation_has_its_own_checksum(self):
        changed = deepcopy(self.clean)
        changed["preparation"]["cpu_seconds"] += 0.001
        with self.assertRaises(ValueError):
            controller.verify_measured(changed)
        self.assertEqual(self.clean["preparation_sha256"], digest(self.clean["preparation"]))
