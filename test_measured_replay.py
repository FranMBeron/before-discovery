"""Consistency checks on locally measured synthetic records, without re-dispatch."""
from contextlib import ExitStack
from copy import deepcopy
import json
import time
import unittest
from unittest.mock import patch

import controller
from ledger import digest


class MeasuredReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clean = controller.measured_cycle(13)
        launch = controller._launch
        indices = iter(range(18))

        def with_faults(root, request, deadline):
            index = next(indices)
            if index == 0:
                raise controller._NotStarted()
            if index == 1:
                # Expire during collection, after a real successful spawn.
                collect = controller._collect
                with patch("controller._collect",
                           side_effect=lambda child, end, cancel: collect(child, time.monotonic(), cancel)):
                    result = launch(root, request, deadline)
                    return result
            status, data, cpu = launch(root, request, deadline)
            if index == 2:
                data = data[:-1]
            if index == 3:
                cpu = None
            if index == 4:
                cpu += request["limits"]["cpu_seconds"]
            return status, data, cpu

        with patch("controller._launch", side_effect=with_faults):
            cls.faulted = controller.measured_cycle()

    def test_saved_normal_and_faulted_cycles_verify_without_worker_access(self):
        rows = self.faulted["rows"]
        self.assertEqual([row["status"] for row in rows[:5]],
                         ["crash", "timeout", "rejected", "rejected", "budget_exhausted"])
        self.assertIs(rows[0]["dispatched"], False)
        self.assertTrue(all(row["dispatched"] is True for row in rows[1:]))
        self.assertIsNone(rows[3]["worker_cpu_seconds"])
        self.assertEqual(rows[4]["simulated_tokens"], 2)
        with ExitStack() as stack:
            blocked = [stack.enter_context(patch(target, side_effect=AssertionError)) for target in (
                "controller.measured_cycle", "controller._launch", "controller.subprocess.Popen",
                "mock_provider.ScriptedProvider.propose", "fixture_tools.SyntheticTools.execute")]
            for original, args in ((self.clean, (13,)), (self.faulted, ())):
                snapshot = json.loads(json.dumps(original, allow_nan=False))
                self.assertEqual(snapshot["rows_sha256"], digest(snapshot["rows"]))
                self.assertIsNone(controller.verify_measured(snapshot, *args))
                self.assertEqual(snapshot, original)
            for operation in blocked:
                operation.assert_not_called()

    def reject_row_change(self, index, *, faulted=False, **changes):
        snapshot = deepcopy(self.faulted if faulted else self.clean)
        snapshot["rows"][index].update(changes)
        # Recompute the public checksum to exercise semantic validation.
        snapshot["rows_sha256"] = digest(snapshot["rows"])
        with self.subTest(index=index, changes=changes), self.assertRaises(ValueError):
            controller.verify_measured(snapshot, 42 if faulted else 13)

    def test_canonical_protocol_plan_input_and_source(self):
        with self.assertRaises(ValueError):
            controller.verify_measured(self.clean)
        for changes in (dict(mode="synthetic-check"), dict(live_ready=True), dict(extra=None),
                        dict(plan_sha256=digest("other")), dict(input_sha256=digest("other")),
                        dict(source_sha256=digest("other")), dict(protocol_sha256=digest("other")),
                        dict(rows_sha256=digest("other")), dict(preparation={}),
                        dict(preparation=dict(self.clean["preparation"], cpu_seconds=-1))):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                controller.verify_measured(dict(self.clean, **changes), 13)

    def test_complete_ordered_assignments_and_unique_sessions(self):
        rows = self.clean["rows"]
        for changed in (rows[1:], rows + [rows[0]], [rows[1], *rows[1:]],
                        rows[::-1], tuple(rows)):
            snapshot = dict(self.clean, rows=changed, rows_sha256=digest(changed))
            with self.assertRaises(ValueError):
                controller.verify_measured(snapshot, 13)
        for change in (dict(workspace=rows[1]["workspace"]), dict(arm=rows[1]["arm"]),
                       dict(block=False), dict(input_sha256=digest("stale")),
                       dict(request_sha256=digest("stale request")),
                       dict(session=rows[1]["session"]), dict(session=""), dict(extra=True)):
            self.reject_row_change(0, **change)
        # The per-request digest also binds the session to the original request.
        snapshot = deepcopy(self.clean)
        first = snapshot["rows"][0]
        later = next(row for row in snapshot["rows"][1:] if row["arm"] == first["arm"])
        self.reject_row_change(0, session=later["session"], request_sha256=later["request_sha256"])
        first["session"], later["session"] = later["session"], first["session"]
        snapshot["rows_sha256"] = digest(snapshot["rows"])
        with self.assertRaises(ValueError):
            controller.verify_measured(snapshot, 13)

    def test_dispatch_measurements_and_failures_are_consistent(self):
        for changes in (dict(dispatched=False), dict(dispatched=1), dict(status="timeout"),
                        dict(worker_cpu_seconds=None), dict(worker_cpu_seconds=True),
                        dict(worker_cpu_seconds=self.clean["rows"][0]["worker_cpu_seconds"] + 1),
                        dict(controller_cpu_seconds=-1),
                        dict(wall_seconds=0), dict(simulated_tokens=0),
                        dict(simulated_tokens=True), dict(simulated_tokens=None)):
            self.reject_row_change(0, **changes)
        for index, changes in ((0, dict(dispatched=True)), (0, dict(worker_cpu_seconds=1)),
                               (1, dict(status="ok")), (2, dict(simulated_tokens=2)),
                               (3, dict(worker_cpu_seconds=0.0)), (4, dict(status="ok"))):
            self.reject_row_change(index, faulted=True, **changes)

    def test_reports_and_checkpoint_ownership(self):
        rows = self.clean["rows"]
        index = {row["arm"]: i for i, row in enumerate(rows)}
        state = rows[index["C"]]["state_sha256"]
        for arm in ("A", "B"):
            self.reject_row_change(index[arm], state_sha256=state)
        for invalid in (None, "", "0" * 64):
            self.reject_row_change(index["C"], state_sha256=invalid)
        incorrect = {"value": -1, "control": 0}
        for bad in (None, {}, dict(rows[0]["report"], evidence_sha256=digest("stale")),
                    dict(incorrect, evidence_sha256=digest(incorrect))):
            self.reject_row_change(0, report=bad)

    def test_trials_events_and_paired_summary_are_rebuilt(self):
        for change in (
            lambda s: s["trials"].pop(),
            lambda s: s["trials"][0].update(success=True, failure_reason=None),
            lambda s: s["trials"][0].update(replay_success=False),
            lambda s: s["trials"][0]["observation"]["metrics"].update(tokens=2),
            lambda s: s["trials"][0]["observation"]["limits"].update(tokens=50),
            lambda s: s["trials"][0]["observation"]["events"][0].update(kind="tool"),
            lambda s: s["arms"]["A"].update(successes=1),
            lambda s: s["contrasts"]["C-B"]["pairs"][0].update(difference=1),
        ):
            snapshot = deepcopy(self.clean)
            change(snapshot["summary"])
            with self.subTest(change=change), self.assertRaises(ValueError):
                controller.verify_measured(snapshot, 13)
