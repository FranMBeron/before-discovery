"""Integration checks of the bounded open investigation, using invented inputs."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from executor_recovery import Journal
from executor_report import calibrated
from executor_resources import LIMITS
from investigation import Dependencies
from investigation_slot import Investigation, MAX_STEPS, drive
from ledger import digest
import synthetic_fields
import transport


class InvestigationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.raw, self.truth = synthetic_fields.generate(2445, 0)
        self.job = dict(arm="C", tools=True, input_sha256=self.truth["input_sha256"],
                        scenario=None, session=digest("private"))
        self.protocol = digest("test protocol")

    def trial(self, name, strategy="survey", limits=None, deps=None):
        deps = deps or Dependencies(provider=transport.Fixture(strategy))
        limits = limits or LIMITS
        job = dict(self.job, session=digest(name))
        path = self.root / name
        binding = dict(job=job, provider=deps.provider.identity(), limits=limits)
        journal = Journal(path, binding, create=True)
        args = (deps, self.protocol, job, self.raw, limits, self.root / (name + "-home"))
        result = drive(*args, journal)
        with patch("subprocess.Popen", side_effect=AssertionError), \
                patch.object(transport.Fixture, "turn", side_effect=AssertionError), \
                patch.object(transport.Fixture, "validate", side_effect=AssertionError), \
                patch.object(synthetic_fields, "observe", side_effect=AssertionError):
            for verify in (True, False):
                reopened = Journal(path, binding)
                replay = drive(*args, reopened, verify=verify)
                self.assertEqual(replay.memory, result.memory)
                self.assertEqual(replay.charges, result.charges)
                self.assertEqual(replay.samples, result.samples)
                self.assertEqual(reopened.records, journal.records)
        return result, journal

    def test_competing_policies_share_brief_and_change_turn_order(self):
        starts = []
        steps = set()
        for strategy in ("survey", "partition"):
            slot, journal = self.trial(strategy, strategy)
            self.assertEqual(journal.outcome["status"], "submitted")
            starts.append(journal.records[1]["request"]["payload"])
            steps.add(len(slot.history))
            self.assertEqual(slot.history[0]["op"], "edit" if strategy == "survey" else "stack")
            self.assertTrue(calibrated(slot.history))
            verdict = synthetic_fields.score(self.raw, self.truth, slot.samples, slot.submission)
            self.assertTrue(verdict["passed"])
            self.assertNotIn(slot.submission["value"], {None, -4, 0, 4})
            self.assertEqual(slot.memory["status"], "submitted")
            self.assertTrue(all(p["ref"] in slot.submission["refs"] for p in slot.memory["hypotheses"]))
        self.assertEqual(starts[0], starts[1])
        self.assertGreater(len(steps), 1)

    def test_revise_and_abandon_are_replayed_from_real_fixture_turns(self):
        # The lower half is empty. A partition can abandon that claim and
        # cite its earlier scan when checking the remaining portion.
        self.raw, self.truth = synthetic_fields.generate(2445, 3)
        self.job.update(input_sha256=self.truth["input_sha256"])
        self.assertGreater(self.truth["dx"], 0)
        survey, _ = self.trial("refine")
        partition, _ = self.trial("discard", "partition")
        for slot, retirement in ((survey, "revised"), (partition, "abandoned")):
            self.assertEqual(slot.submission["value"], self.truth["dx"])
            first, last = slot.memory["hypotheses"]
            self.assertEqual(first["assessment"], "contradicted")
            self.assertEqual(first["status"], retirement)
            self.assertEqual(last["status"], "supported")
            self.assertEqual(last["refs"], [first["ref"]])
            self.assertEqual(last["revises"], first["id"] if retirement == "revised" else None)
        self.assertEqual([a["op"] for a in partition.history].count("abandon"), 1)

    def test_reservation_denial_and_voluntary_stop_are_distinct(self):
        for arm in "ABC":
            self.job.update(arm=arm, tools=arm != "A")
            for cap, reason in ((0, "budget_exhausted"), (4, "stopped")):
                slot, journal = self.trial(arm + str(cap), limits=dict(LIMITS, cost=cap))
                self.assertEqual(journal.outcome["status"], reason)
                self.assertIsNone(slot.submission)
                self.assertEqual(journal.outcome["observed"]["cost"], 0 if not cap else 2)
                self.assertEqual(len(journal.records), 1 if not cap else 3)

    def test_dishonest_receipt_is_not_saved_as_a_zero_cost_turn(self):
        class BadBill(transport.Fixture):
            def turn(self, *args, **kwargs):
                return dict(super().turn(*args, **kwargs), cost=0)

            def validate(self, *args, **kwargs):
                pass
        _, journal = self.trial("altered", deps=Dependencies(provider=BadBill()))
        self.assertEqual(journal.outcome["status"], "pending")
        row = journal.records[-1]
        self.assertEqual(row["stage"], "claimed")
        self.assertIsNone(row["receipt"])
        self.assertGreater(row["request"]["hold"]["cost"], 0)

    def test_observer_mutation_cannot_rewrite_authority_or_proposal(self):
        job = dict(self.job, scenario="abstain")
        journal = Journal(self.root / "record", job, create=True)

        def mutate(stage, job, request):
            job.update(tools=False, arm="A")
            request["payload"].clear()
            request["hold"].clear()
            request["action"] = "altered"

        args = (Dependencies(), self.protocol, job, self.raw, LIMITS, self.root / "private", journal)
        drive(*args, checkpoint=mutate)
        self.assertEqual(journal.outcome["status"], "abstained")
        self.assertEqual(job["arm"], "C")
        self.assertTrue(job["tools"])
        with patch("subprocess.Popen", side_effect=AssertionError):
            drive(*args, verify=True)

    def test_retained_reply_cannot_change_the_next_grant(self):
        retained = []

        class Recorder(transport.Fixture):
            def turn(self, *args, **kwargs):
                receipt = super().turn(*args, **kwargs)
                retained.append(receipt)
                return receipt

        for phase in ("returned", "recorded", "settled"):
            job = dict(self.job, arm="A", tools=False, scenario="abstain")
            journal = Journal(self.root / phase, job, create=True)

            def change_original(stage, _, request):
                if stage == phase and request["kind"] == "provider":
                    decision = retained[-1]["decision"]
                    decision.clear()
                    decision.update(op="stack", start=0, stop=1, stride=1)

            args = (Dependencies(provider=Recorder()), self.protocol, job, self.raw,
                    LIMITS, self.root / (phase + "-home"), journal)
            with patch.object(synthetic_fields, "observe", side_effect=AssertionError("A got stack")):
                drive(*args, checkpoint=change_original)
                self.assertEqual(journal.outcome["status"], "abstained")
                drive(*args, verify=True)

    def test_changed_strategy_after_freeze_never_dispatches(self):
        deps = Dependencies(provider=transport.Fixture("partition"))
        pin = transport.Fixture("survey").identity()
        journal = Journal(self.root / "record", self.job, create=True)
        args = (deps, self.protocol, self.job, self.raw, LIMITS, self.root / "private", journal)
        with patch.object(transport.Fixture, "turn", side_effect=AssertionError):
            drive(*args, provider_spec=pin)
            self.assertEqual(journal.outcome["status"], "pending")
            self.assertEqual(journal.records[-1]["stage"], "claimed")
            drive(*args, verify=True, provider_spec=pin)

    def test_failed_worker_io_keeps_original_reservation(self):
        with patch.object(transport.Fixture, "turn", side_effect=OSError("fixture I/O failure")):
            _, journal = self.trial("io")
        self.assertEqual(journal.outcome["status"], "pending")
        self.assertEqual(journal.records[-1]["stage"], "claimed")

    def test_reject_foreign_refs_unsupported_operations_and_out_of_scope_edits(self):
        for arm in "ABC":
            job = dict(self.job, arm=arm, tools=arm != "A")
            slot = Investigation(Dependencies(), self.protocol, job, self.raw, LIMITS, self.root)
            for decision in (dict(op="submit", value=1, refs=[digest("foreign")]),
                             dict(op="stop", refs=[digest("foreign")], reason="stop"),
                             dict(op="abstain", reason="ok", refs=[], command="ignored"),
                             dict(op="edit", files={"../file": {}}), dict(op="restore", revision=9),
                             dict(op="read"), dict(op="shell", code="text"), dict(op="plan")):
                with self.assertRaises(ValueError):
                    slot._validate(decision)
            probe = dict(op="stack", start=-10, stop=6, stride=1)
            if arm == "B":
                slot._validate(probe)
            else:
                with self.assertRaises(ValueError):
                    slot._validate(probe)
            if arm != "C":
                with self.assertRaises(ValueError):
                    slot._validate(dict(probe, op="raw", plan={}))

    def test_bounded_context_keeps_complete_observations_and_citation_targets(self):
        slot = Investigation(Dependencies(), self.protocol, self.job, self.raw, LIMITS, self.root)
        for start in range(-12, -12 + MAX_STEPS - 1):
            slot.observations.append(synthetic_fields.replay(
                self.raw, dict(op="raw", start=start, stop=12, stride=1)))
        slot.spec = dict(slot.spec, max_prompt_bytes=10000)
        before = deepcopy(slot.observations)
        view = slot._context(LIMITS)
        self.assertLessEqual(len(json.dumps(view, separators=(",", ":")).encode()),
                             slot.spec["max_prompt_bytes"])
        self.assertTrue(0 < len(view["observations"]) < len(before))
        self.assertEqual(view["observations"], before[-len(view["observations"]):])
        self.assertEqual(slot.observations, before)

    def test_restore_invalidates_test_even_when_restoring_the_same_files(self):
        rows = [dict(op="edit", result=dict(digest="a")),
                dict(op="test", result=dict(digest="a", passed=True)),
                dict(op="read", result=dict(digest="a"))]
        self.assertTrue(calibrated(rows))
        rows.append(dict(op="restore", result=dict(digest="b")))
        self.assertFalse(calibrated(rows))
        rows.append(dict(op="test", result=dict(digest="b", passed=True)))
        self.assertTrue(calibrated(rows))


if __name__ == "__main__":
    unittest.main()
