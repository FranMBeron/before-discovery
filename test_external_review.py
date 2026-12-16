"""Independent hostile checks for measured time, admission and blind scoring."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

import controller
import evaluator
from ledger import atomic_write, digest, file_digest
from test_evaluator import observed, receipt


class ControllerReviewTests(unittest.TestCase):
    def setUp(self):
        plan, self.image, self.common, *_ = controller._fixture(21)
        self.job = next(j for j in plan["assignments"] if j["arm"] == "C")
        self.request = dict(self.common, route="runtime", session=digest("claim"))

    def test_depleted_deadline_before_spawn_never_starts_a_process(self):
        clock = time.monotonic
        offset = 0
        unlink = Path.unlink

        def delayed(path, *args, **kwargs):
            nonlocal offset
            unlink(path, *args, **kwargs)
            if path.name == "request.json":
                offset = 121

        with patch.object(Path, "unlink", delayed), \
                patch("controller.time.monotonic", side_effect=lambda: clock() + offset), \
                patch("controller.subprocess.Popen", side_effect=OSError) as spawn:
            row, obs = controller._trial(self.job, self.request, self.image)
        spawn.assert_not_called()
        self.assertFalse(row["dispatched"])
        self.assertEqual(obs["attempts"], 0)
        self.assertEqual(row["status"], "timeout")

    def test_shared_home_mode_blocks_admission(self):
        stage = controller._stage

        def shared(root, files):
            stage(root, files)
            (root / "home").chmod(0o755)

        with patch("controller._stage", side_effect=shared), \
                patch("controller._launch", side_effect=OSError) as launch:
            row, obs = controller._trial(self.job, self.request, self.image)
        launch.assert_not_called()
        self.assertEqual(obs["attempts"], 0)
        self.assertEqual(row["status"], "rejected")

    def test_early_exhaustion_on_planning_reservation_still_replays(self):
        self.common["limits"]["tokens"] = 2
        row, obs = controller._trial(self.job, self.request, self.image)
        self.assertEqual(row["status"], "budget_exhausted")
        self.assertFalse(row["dispatched"])
        self.assertEqual(controller._verify_row(row, self.job, self.common), obs)

    def test_overlapping_trial_or_verification_cannot_replay_as_serial(self):
        cycle = controller.measured_cycle(21)
        first, second, *_ = cycle["rows"]
        for start in (first["start"], first["start"] + first["wall_seconds"]):
            with self.subTest(start=start):
                first["verification"]["wall_seconds"] += 1
                second.update(start=start, deadline=start + 120)
                cycle["rows_sha256"] = digest(cycle["rows"])
                with self.assertRaises(ValueError):
                    controller.verify_measured(cycle, 21)

    def test_packet_cannot_attest_a_state_replaced_during_verification(self):
        launch = controller._launch

        def stale(root, request, deadline):
            status, output, cpu = launch(root, request, deadline)
            self.assertEqual(status, "ok")
            path = root / "scratch/state.json"
            state = json.loads(path.read_text())
            head = json.loads(path.with_suffix(".json.ledger").read_text())
            state.pop("sha256")
            state["records"][-1].update(used=None, receipt=None)
            state["sha256"] = digest(state)
            self.assertEqual(digest(state), head["previous"])
            atomic_write(path, state)
            packet = dict(json.loads(output), state_sha256=file_digest(path))
            return status, json.dumps(packet, sort_keys=True).encode(), cpu

        with patch("controller._launch", side_effect=stale):
            for fixture in (controller._fixture(21), controller._sky_fixture(21, False)):
                _, image, common, *_ = fixture
                request = dict(common, route="runtime", session=digest("scope"))
                with self.subTest(task=request.get("task")):
                    row, _ = controller._trial(self.job, request, image)
                    self.assertEqual(row["status"], "rejected")
                    self.assertIsNone(row["state_sha256"])

    def test_successful_leader_exit_does_not_leave_group_running(self):
        # A trusted fixture closes stdout in a fork and leaves the leader early.
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "escaped"
            controller._stage(root, {"fixture_worker.py": b"""
import os, time
from pathlib import Path
if os.fork() == 0:
    os.close(1)
    Path("started").touch()
    time.sleep(.4)
    Path("escaped").touch()
    os._exit(0)
while not Path("started").exists():
    time.sleep(.005)
"""})
            status, _, _ = controller._launch(root, self.request, time.monotonic() + 5)
            self.assertEqual(status, "ok")
            self.assertTrue((root / "started").exists())
            time.sleep(.5)
            self.assertFalse(marker.exists())


class ScoringReviewTests(unittest.TestCase):
    def test_sky_rule_cannot_bypass_binary_scoring_via_constructor(self):
        try:
            rules = evaluator.Rules("sky-pair.v1", 0, 0)
        except ValueError:
            return
        row = evaluator.score(rules, receipt(0), observed(), receipt(0))
        self.assertEqual(row["validated_detections"], 0)
        self.assertEqual(row["classification"], "TN")

    def test_another_submission_is_not_an_independent_replay(self):
        rules = evaluator.freeze_binary("review", 1)
        first, second = receipt(1), receipt(1)
        submissions = [dict(elapsed=1, report=first, replay=second),
                       dict(elapsed=2, report=second, replay=first)]
        outcome = evaluator.score_submissions(rules, submissions, observed())
        self.assertFalse(outcome["success"])
        self.assertIsNone(outcome["time_to_valid"])

    def test_aggregate_must_not_emit_nonfinite_cost(self):
        jobs = controller.preview(33)["assignments"]
        row = evaluator.score(evaluator.freeze_binary("review", 1), receipt(1),
                              observed(cost=1e308), receipt(1))
        try:
            summary = evaluator.aggregate(jobs, {j["workspace"]: row for j in jobs})
        except ValueError:
            return
        json.dumps(summary, allow_nan=False)
