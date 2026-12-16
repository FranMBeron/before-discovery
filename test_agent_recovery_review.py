"""Adversarial checks on real disposable participants and controller-side recovery."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from agent_audit import assess
from agent_control import Trial
from dispatch_ledger import DispatchLedger
from ledger import atomic_write, digest
from offline_campaign import Fixture, _validate_row
from offline_process import Channel


class RecoveryReviewTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.fixture = Fixture(101, 4, digest("independent-offline-review"))
        _, self.evidence, _ = self.fixture.prepare(self.root)
        self.jobs = self.fixture.spec["assignments"]

    def trial(self, job, fault=None):
        name = job["workspace"]
        slot = self.evidence["slots"][name]
        return Trial(job, self.fixture.request(job, slot), self.fixture.image, slot,
                     self.root / "slots" / name, self.root / ("book-" + name), fault=fault)

    def test_interrupted_projection_retains_assignment_and_never_reissues_work(self):
        # Throw *after* the independent ledger commit, before the participant
        # projection. An actual interrupted file write is not a scripted fault.
        grant = Channel.grant
        for job, boundary in zip(self.jobs, ("reserve", "claim", "record", "settle")):
            with self.subTest(boundary=boundary):
                trial = self.trial(job)
                interruptions, issued = [], []

                def interrupt(path, value):
                    if (path == trial.args[0] and not interruptions
                            and len(value["records"]) == 2):
                        event = value["records"][-1]
                        point = ("settle" if event["settled"] else "record" if event["receipt"]
                                 else "claim" if event["claimed"] else "reserve")
                        if point == boundary:
                            interruptions.append(event["action"])
                            raise InterruptedError
                    return atomic_write(path, value)

                def count(channel, action, **kwargs):
                    if kwargs.get("mode") != "restore":
                        issued.append(action)
                    return grant(channel, action, **kwargs)

                with patch("ledger.atomic_write", side_effect=interrupt), patch.object(Channel, "grant", count):
                    row = trial.run()
                self.assertEqual(len(interruptions), 1)
                self.assertEqual(row["workspace"], job["workspace"])
                recovered = DispatchLedger(*trial.args, resume=True)
                self.assertEqual(row["records"], recovered.records)
                self.assertEqual(len(set(issued)), len(issued))
                self.assertEqual(issued.count(interruptions[0]), int(boundary in ("record", "settle")))
                if boundary in ("record", "settle"):
                    self.assertEqual(row["records"][1]["receipt"]["usage"]["cost"], 2)
                if boundary == "claim":
                    self.assertEqual(recovered.pending["action"], interruptions[0])
                    self.assertIsNone(recovered.pending["receipt"])

    def test_prepared_claim_requires_identical_reconstructed_next_intent(self):
        trial = self.trial(next(j for j in self.jobs if j["arm"] == "C"), fault="prepared")
        grant = Channel.grant
        drift, dispatched = [], []

        def alter_next_intent(channel, action, **kwargs):
            if drift and kwargs.get("mode") != "restore":
                dispatched.append(action)
                raise ValueError("a changed intent reached the grant boundary")
            reply = grant(channel, action, **kwargs)
            if kwargs.get("mode") == "restore" and channel.intent.get("kind") == "tool":
                channel.intent["payload"]["arguments"]["dx"] = 1
                drift.append(True)
            return reply

        with patch.object(Channel, "grant", alter_next_intent):
            row = trial.run()
        self.assertEqual(drift, [True])
        self.assertEqual(dispatched, [])
        self.assertFalse(row["records"][-1]["claimed"])
        self.assertNotEqual(row["status"], "ok")

    def test_cpu_overrun_during_final_accounting_changes_terminal_cause(self):
        trial = self.trial(self.jobs[0])
        sample = trial.meter.sample

        def late_charge():
            wall, cpu, raw, sent = sample()
            if trial.outcome is not None:
                cpu = trial.meter.limits["cpu_seconds"] + 1
            return wall, cpu, raw, sent

        with patch.object(trial.meter, "sample", side_effect=late_charge):
            row = trial.run()
        self.assertGreater(row["tail"]["cpu_seconds"], 0)
        self.assertEqual(row["status"], "budget_exhausted")
        self.assertNotEqual(row["terminal_cause"], "submitted")

    def test_replay_cannot_credit_zero_worker_resources_after_public_rehash(self):
        job = self.jobs[0]
        original = self.trial(job).run()
        self.assertEqual(original["status"], "ok")
        slot = self.evidence["slots"][job["workspace"]]
        for name in ("bytes_read", "bytes_transferred", "memory_bytes", "cpu_seconds"):
            with self.subTest(metric=name):
                row = deepcopy(original)
                for record in row["records"]:
                    receipt = record["receipt"]
                    receipt["usage"][name] = 0
                    receipt.pop("sha256")
                    receipt["sha256"] = digest(receipt)
                row["tail"][name] = 0
                try:
                    request = _validate_row(self.fixture, job, slot, row, 0)
                    outcome = assess(request, row, True)
                except ValueError:
                    continue
                self.assertFalse(outcome["success"], "impossible worker telemetry was accepted")

    def test_worker_rejects_read_write_raw_descriptor_before_first_operation(self):
        import os
        import subprocess
        from tempfile import TemporaryFile

        # fdopen(fd, "rb").writable() only tests the wrapper. Substitute an
        # unlinked descriptor with identical bytes but writable OS permissions.
        trial = self.trial(self.jobs[0])
        launch = subprocess.Popen
        issued = []
        grant = Channel.grant

        def mutable_input(argv, **options):
            source, = options["pass_fds"]
            with TemporaryFile(dir=self.root) as stream:
                stream.write(os.pread(source, 131072, 0))
                stream.seek(0)
                options["pass_fds"] = (stream.fileno(),)
                command = [*argv[:-2], str(stream.fileno()), argv[-1]]
                return launch(command, **options)

        def count(channel, action, **kwargs):
            issued.append(action)
            return grant(channel, action, **kwargs)

        with patch("offline_process.subprocess.Popen", side_effect=mutable_input), \
                patch.object(Channel, "grant", count):
            row = trial.run()
        self.assertNotEqual(row["status"], "ok")
        self.assertEqual(issued, [])

    def test_failed_receipt_commit_exposes_remaining_measured_deltas_exactly_once(self):
        import json
        import os
        from agent_audit import observe

        replace = os.replace
        for job, index in zip(self.jobs, (0, 1, 5)):
            with self.subTest(index=index):
                trial = self.trial(job)
                samples = []

                def interrupt(source, destination):
                    if Path(destination).name == trial.args[0].name + ".ledger":
                        records = json.loads(Path(source).read_text())["current"]["records"]
                        if (len(records) == index+1 and records[-1]["receipt"]
                                and not records[-1]["settled"] and not samples):
                            samples.append(trial.meter.sample())
                            raise InterruptedError
                    return replace(source, destination)

                with patch("ledger.os.replace", side_effect=interrupt):
                    row = trial.run()
                self.assertEqual(len(samples), 1)
                self.assertIsNone(row["records"][-1]["receipt"])
                obs = observe(row, self.fixture.pin, self.fixture.spec["limits"])
                self.assertIsNone(obs["metrics"]["tokens"])
                self.assertEqual(obs["metrics"]["bytes_read"], trial.meter.read)
                self.assertEqual(obs["metrics"]["bytes_transferred"], trial.meter.traffic)
                self.assertGreaterEqual(obs["metrics"]["cpu_seconds"], samples[0][1])

    def test_external_orchestration_cannot_hide_extra_or_unknown_charges(self):
        job = self.jobs[0]
        original = self.trial(job).run()
        slot = self.evidence["slots"][job["workspace"]]
        for change in (dict(cost=None), dict(cost=1), dict(input_tokens=1), dict(reasoning_tokens=True)):
            with self.subTest(change=change):
                row = deepcopy(original)
                row["tail"].update(change)
                with self.assertRaises(ValueError):
                    _validate_row(self.fixture, job, slot, row, 0)
