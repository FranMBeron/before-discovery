"""Hostile pre-commit checks on real generated worker transcripts.

Rebind edited synthetic actions to valid observer hashes. A bad transcript
must fail the controller's own checks before an external snapshot is pinned.
"""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from agent_audit import assess
from agent_control import action_id
from agent_session import AgentSession
from ledger import digest
from offline_campaign import Fixture, _validate_row
from test_agent_session import drive, request


class CodingReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = Fixture(101, 4, digest("synthetic-review"))
        cls.jobs, cls.rows = {}, {}
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            _, cls.evidence, _ = cls.fixture.prepare(root)
            for job in cls.fixture.spec["assignments"][:6]:
                key = job["arm"] + str(job["block"])
                if job["block"] == 0 or key == "C1":
                    cls.jobs[key] = job
                    cls.rows[key] = cls.fixture.run_slot(job, cls.evidence, root)

    def evaluate(self, key, row):
        slot = self.evidence["slots"][row["workspace"]]
        request = _validate_row(self.fixture, self.jobs[key], slot, row, 0)
        return assess(request, row, True)

    def must_not_pass(self, key, row):
        # Recompute public request/action/receipt commitments but leave
        # measurements, budget, fixture, session and assignment unchanged.
        binding = dict(schema="dispatch.v1", trial=row["session"], protocol_sha256=self.fixture.pin,
                       limits=self.fixture.spec["limits"])
        records = row["records"]
        records[-1]["payload"]["submission_sha256"] = digest(records[-1]["receipt"]["result"])
        for index, action in enumerate(records):
            action["action"] = action_id(row["session"], index, action["kind"], action["payload"])
            request = {k: action[k] for k in ("action", "kind", "payload", "usage", "seconds")}
            receipt = action["receipt"]
            receipt.update(action=action["action"], request_sha256=digest([binding, request]))
            receipt.pop("sha256")
            receipt["sha256"] = digest(receipt)
        try:
            score = self.evaluate(key, row)
        except ValueError:
            return
        self.assertFalse(score["success"], "inconsistent evidence was credited")

    def test_ordinary_program_must_explain_the_reported_reduction(self):
        for output in (["unregistered"], [0.], ["total", "sum"]):
            with self.subTest(program=output):
                row = deepcopy(self.rows["A0"])
                proposal, coding = row["records"][5:7]
                self.assertEqual(proposal["receipt"]["result"], coding["payload"])
                proposal["receipt"]["result"]["outputs"]["flux"] = output
                coding["payload"]["outputs"]["flux"] = output
                self.must_not_pass("A0", row)

    def test_caller_edits_cannot_change_bound_scene_or_brief(self):
        with TemporaryDirectory() as folder:
            original = request("raw", 4)
            session = AgentSession(original, Path(folder)/"state")
            original["inputs"]["frames"][0]["pixels"][12][10] += 1e5
            original["brief"] = "changed after binding"
            try:
                history, final = drive(session)
            except ValueError:
                return
            self.assertEqual(final["report"]["control"], 0)
            self.assertEqual(history[0][0]["payload"]["prompt"]["brief"], "Invented task")

    def test_other_trial_cannot_supply_claims_or_checkpoint(self):
        source = self.rows["C1"]["records"]
        for index in (5, 6, -1):
            with self.subTest(index=index):
                row = deepcopy(self.rows["C0"])
                target = row["records"][index]
                if index == -1:
                    target, other = target["receipt"]["result"], source[index]["receipt"]["result"]
                    field = "state_sha256"
                else:
                    target, other = target["payload"], source[index]["payload"]
                    field = "claim"
                self.assertNotEqual(target[field], other[field])
                target[field] = other[field]
                self.must_not_pass("C0", row)

    def test_cross_trial_context_cannot_supply_evidence_refs(self):
        row = deepcopy(self.rows["C0"])
        for i in (8, 11, 14):
            foreign = self.rows["C1"]["records"][i]
            local = row["records"][i]
            self.assertNotEqual(local["receipt"]["result"]["refs"], foreign["receipt"]["result"]["refs"])
            local["payload"]["prompt"]["context"] = foreign["payload"]["prompt"]["context"]
            local["receipt"]["result"]["refs"] = foreign["receipt"]["result"]["refs"]
        self.must_not_pass("C0", row)

    def test_context_cannot_relabel_hypotheses_or_supply_hidden_answers(self):
        for patch in ({"supported": True}, {"expected": "follow the positive side"},
                      {"resolution_refs": [digest("foreign")]}):
            with self.subTest(patch=patch):
                row = deepcopy(self.rows["C0"])
                prompt = row["records"][8]["payload"]["prompt"]
                lines = prompt["context"].splitlines()
                hypothesis = json.loads(lines[1])
                self.assertEqual(hypothesis["type"], "hypothesis")
                self.assertNotEqual(hypothesis.get(next(iter(patch))), next(iter(patch.values())))
                hypothesis.update(patch)
                lines[1] = json.dumps(hypothesis, separators=(",", ":"))
                prompt["context"] = "\n".join(lines)
                self.must_not_pass("C0", row)

    def test_unexpected_submission_fields_and_unavailable_c_state(self):
        for edit in (dict(arm="B"), dict(state_sha256=digest("foreign"))):
            with self.subTest(edit=edit):
                row = deepcopy(self.rows["B0"])
                row["records"][-1]["receipt"]["result"].update(edit)
                self.must_not_pass("B0", row)

    def test_coordinated_edits_to_checkpoint_and_transcript_are_not_evidence(self):
        for field in ("hypothesis", "allowance", "claim", "binding", "reservation"):
            with self.subTest(field=field):
                row = deepcopy(self.rows["C0"])
                saved = json.loads(row["checkpoint"])
                saved.pop("sha256")
                plan = saved["records"][2]
                external = row["records"][8]["payload"]
                self.assertEqual(plan["key"], external["claim"])
                if field == "hypothesis":
                    lines = external["prompt"]["context"].splitlines()
                    hypothesis = json.loads(lines[1])
                    hypothesis["supported"] = not hypothesis["supported"]
                    lines[1] = json.dumps(hypothesis, separators=(",", ":"))
                    context = "\n".join(lines)
                    plan["proposal"]["context"] = external["prompt"]["context"] = context
                    # Recompute even the private claim chain. Evidence has to
                    # agree with measured values, not merely with itself.
                    history = digest([saved["trial_id"], saved["protocol_sha256"],
                                      saved["input_sha256"], saved["token_limit"]])
                    claims = [r["payload"] for r in row["records"] if "claim" in r["payload"]]
                    for i, (entry, payload) in enumerate(zip(saved["records"], claims)):
                        kind = "plan" if i % 2 == 0 else "tool"
                        stamp = digest([history, kind, i//2, entry["proposal"], entry["tokens"]])
                        payload["claim"] = entry["key"] = f"{kind}-{i//2}-{stamp}"
                        history = digest([history, entry])
                elif field == "allowance":
                    plan["proposal"]["remaining"] += 1
                elif field == "claim":
                    plan["key"] = external["claim"] = "plan-1-" + digest("invented")
                elif field == "binding":
                    saved["protocol_sha256"] = digest("unrelated")
                else:
                    plan["tokens"] += 1
                saved["sha256"] = digest(saved)
                row["checkpoint"] = json.dumps(saved, indent=2) + "\n"
                final = row["records"][-1]["receipt"]["result"]
                final["state_sha256"] = sha256(row["checkpoint"].encode()).hexdigest()
                self.must_not_pass("C0", row)

    def test_setup_and_submission_must_succeed_before_credit(self):
        for index in (0, -1):
            with self.subTest(index=index):
                row = deepcopy(self.rows["A0"])
                row["records"][index]["receipt"]["status"] = "crash"
                self.must_not_pass("A0", row)

    def test_success_requires_consistent_terminal_cause_and_generation(self):
        for edit in (dict(terminal_cause="unresolved_claim"), dict(generation=1)):
            with self.subTest(edit=edit):
                row = deepcopy(self.rows["B0"])
                row.update(edit)
                self.must_not_pass("B0", row)
