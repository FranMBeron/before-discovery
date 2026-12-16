"""Independent checks of the public investigation API with newly invented data."""
from collections import Counter
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch


class Interrupted(Exception):
    """The old controller is gone. Reconstruct from disk on the next call."""


def read(path):
    return json.loads(path.read_bytes())


def token_blocks(message, unit):
    payload = json.dumps(message, separators=(",", ":"), sort_keys=True, allow_nan=False)
    return (len(payload.encode()) + unit - 1) // unit


def fingerprint(value):
    raw = json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)
    return sha256(raw.encode()).hexdigest()


def keys(data):
    if isinstance(data, list):
        for item in data:
            yield from keys(item)
    if isinstance(data, dict):
        yield from data
        for item in data.values():
            yield from keys(item)


class InvestigationAudit(unittest.TestCase):
    def setUp(self):
        import investigation
        import synthetic_fields
        import transport

        self.runner, self.fields, self.provider = investigation, synthetic_fields, transport.Fixture
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "fresh"
        self.pin = investigation.prepare(self.root, 710793, adverse=True)
        self.manifest = read(self.root / "manifest.json")
        self.jobs = self.manifest["assignments"]

    def execute(self, **options):
        return self.runner.execute(self.root, self.pin, **options)["report"]

    def journal(self, job):
        return read(self.root / "records" / job["session"])

    def test_check_full_freeze_and_all_private_allocations_before_first_claim(self):
        orders = [tuple(job["arm"] for job in self.jobs if job["block"] == i)
                  for i in range(6)]
        self.assertCountEqual(orders, permutations("ABC"))
        self.assertEqual(len({j["session"] for j in self.jobs}), 18)
        for i in range(6):
            block = [j for j in self.jobs if j["block"] == i]
            self.assertEqual(len({(j["input_sha256"], j["truth_sha256"]) for j in block}), 1)

        def forbidden(*args):
            self.fail("work authorized before checking the whole campaign")

        def rejected(**options):
            with self.assertRaises(ValueError):
                self.execute(checkpoint=forbidden, **options)
            for job in self.jobs:
                self.assertEqual(self.journal(job)["records"], [])

        alternative = self.runner.Dependencies(provider=self.provider(strategy="partition"))
        rejected(deps=alternative)

        class ChangedTransport(self.provider):
            """Same advertised wire and tariff, different planner implementation."""

            def turn(self, *args, **kwargs):
                raise AssertionError("replaced planner reached")

        class ChangedScorer:
            generate = staticmethod(self.fields.generate)
            schema = staticmethod(self.fields.schema)

            @staticmethod
            def score(*args):
                raise AssertionError("replaced scoring code reached")

        import project

        class ChangedWorkspace:
            schema = staticmethod(project.schema)

            @staticmethod
            def prepare(*args):
                raise AssertionError("replaced workspace reached")

        for name, replacement in (("provider", ChangedTransport()), ("mission", ChangedScorer),
                                  ("workspace", ChangedWorkspace)):
            with self.subTest(changed=name):
                rejected(deps=self.runner.Dependencies(**{name: replacement}))

        generate = self.fields.generate

        def drift(seed, block):
            raw, key = generate(seed, block)
            if block == 5:
                key = dict(key, dx=1 if key["dx"] != 1 else 2)
            return raw, key

        with patch.object(self.fields, "generate", side_effect=drift):
            rejected()
        stale = self.root / "private" / self.jobs[-1]["session"]
        stale.mkdir()
        (stale / "other-trial").write_bytes(b"invented")
        rejected()
        stale.rename(stale.with_name("unassigned"))
        rejected(mode="resume")

    def test_lost_setup_is_quarantined_and_never_dispatched_twice(self):
        with patch("executor_workspace._write", side_effect=Interrupted):
            with self.assertRaises(Interrupted):
                self.execute()
        job = self.jobs[0]
        home = self.root / "private" / job["session"]
        self.assertFalse(home.exists())
        before = self.journal(job)["records"]
        self.assertEqual([row["stage"] for row in before], ["claimed"])
        with patch("project.prepare", side_effect=AssertionError("repeated setup")):
            report = self.execute(mode="resume", cancel=lambda: True)
            self.assertEqual(report["trials"][0]["reason"], "pending")
            self.assertEqual(self.execute(mode="verify"), report)
            self.assertEqual(self.journal(job)["records"], before)
            self.assertFalse(home.exists())

    def interrupted_block(self):
        stops = [(0, "provider", "prepared"), (0, "retry", "recorded"),
                 (1, "coding", "settled"), (3, "provider", "returned"),
                 (4, "provider", "claimed")]
        cancel = Event()
        claims, calls = {}, []

        def checkpoint(stage, job, request):
            where = job["index"], request["kind"], stage
            if stage == "claimed":
                self.assertNotIn(request["action"], claims)
                claims[request["action"]] = job["session"]
            if stops and where == stops[0]:
                stops.pop(0)
                raise Interrupted
            if where == (5, "setup", "prepared"):
                cancel.set()

        original = self.provider.turn

        def trace(provider, action_id, session, context, **options):
            self.assertEqual(claims[action_id], session)
            self.assertNotIn(action_id, calls)
            self.assertFalse(options.keys() - {"cancel", "scenario", "retry_of"})
            self.assertEqual(context, self.pending_view(session, action_id))
            calls.append(action_id)
            return original(provider, action_id, session, context, **options)

        with patch.object(self.provider, "turn", trace), \
                patch.object(self.fields, "score", wraps=self.fields.score) as scorer:
            mode = "run"
            for _ in range(len(stops)):
                with self.assertRaises(Interrupted):
                    self.execute(mode=mode, checkpoint=checkpoint, cancel=cancel)
                mode = "resume"
            report = self.execute(mode=mode, checkpoint=checkpoint, cancel=cancel)
            self.assertFalse(stops)
            self.assertEqual(scorer.call_count, 3)
            payloads = set()
            for args, kwargs in scorer.call_args_list:
                self.assertFalse(kwargs)
                raw, key, evidence, answer = args
                self.assertEqual(sha256(raw).hexdigest(), self.jobs[0]["input_sha256"])
                self.assertEqual(fingerprint(key), self.jobs[0]["truth_sha256"])
                self.assertEqual(set(key), {"input_sha256", "dx", "injected_flux"})
                self.assertFalse({"arm", "session", "scenario", "memory", "strategy"}
                                 .intersection(keys([evidence, answer])))
                self.assertNotIn("op", keys(evidence))
                self.assertNotRegex(json.dumps([evidence, answer]), r'"(stack|raw)"')
                payloads.add(fingerprint([key, evidence, answer]))
            self.assertEqual(len(payloads), 1)
        return report, claims, calls

    def pending_view(self, session, action):
        row = read(self.root / "records" / session)["records"][-1]
        self.assertEqual(row["stage"], "claimed")
        self.assertEqual(row["request"]["action"], action)
        return row["request"]["payload"]

    def check_home(self, job, inodes):
        home = self.root / "private" / job["session"]
        self.assertEqual(home.exists(), job["index"] < 5)
        if home.exists():
            raw = (home / "raw.fits").read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), job["input_sha256"])
            self.assertNotIn(job["truth_sha256"].encode(), raw)
            self.assertTrue({"allocation", "home", "scratch", "cache", "raw.fits"}
                            .issubset(path.name for path in home.iterdir()))
            for path in [home, *home.rglob("*")]:
                self.assertFalse(path.is_symlink())
                stat = path.stat()
                identity = (stat.st_dev, stat.st_ino)
                self.assertNotIn(identity, inodes)
                inodes.add(identity)

    def check_bill(self, receipt, request, session):
        frozen = self.manifest["provider"]
        tariff = frozen["tariff"]
        result = receipt["result"]
        self.assertEqual(result["action_id"], request["action"])
        self.assertEqual(result["session"], session)
        observed = result["transport"]["observed"]
        for key in ("settings", "strategy", "policy_sha256", "cli_sha256"):
            self.assertEqual(observed[key], frozen[key])
        response = {key: result[key] for key in ("status", "decision")}
        prompt = token_blocks(request["payload"], tariff["bytes_per_token"])
        completion = token_blocks(response, tariff["bytes_per_token"])
        usage = result["transport"]["usage"]
        self.assertEqual((usage["input_tokens"], usage["output_tokens"]), (prompt, completion))
        count = prompt + completion
        price = tariff["base_cost"] + 1 + (count - 1) // tariff["tokens_per_cost_unit"]
        for bill in (receipt["usage"], result):
            self.assertEqual((bill["tokens"], bill["cost"]), (count, price))
        self.assertLessEqual(count, frozen["settings"]["context_window"])
        self.assertLessEqual(count, request["hold"]["tokens"])
        self.assertLessEqual(price, request["hold"]["cost"])
        return count, price

    def test_cancelled_reservation_is_not_a_claim_or_an_attempt(self):
        cancel = Event()

        def stop(stage, job, request):
            if stage == "prepared" and request["kind"] == "retry":
                cancel.set()

        report = self.execute(cancel=cancel, checkpoint=stop)
        first = report["trials"][0]
        self.assertEqual(first["reason"], "cancelled")
        self.assertEqual(first["accounting"]["attempts"], 1)
        self.assertEqual(first["actions"], 2)
        self.assertEqual(first["retries"], 0)
        self.assertEqual(first["accounting"]["claims"], first["actions"])
        self.assertEqual(self.execute(mode="verify"), report)

    def test_matched_block_interruption_receipts_privacy_and_blind_replay(self):
        report, claims, calls = self.interrupted_block()
        trials = report["trials"]
        self.assertEqual(Counter(row["reason"] for row in trials),
                         {None: 3, "pending": 2, "cancelled": 13})
        self.assertEqual(set(report["contrasts"]), {"C-B", "B-A", "C-A"})
        self.assertFalse(report["live_ready"])
        self.assertTrue(all(pair["assigned_pairs"] == 6 for pair in report["contrasts"].values()))
        for arm in "ABC":
            members = [trial for trial in trials if trial["arm"] == arm]
            subtotal = sum(trial["observed"]["cost"] for trial in members)
            summary = report["arms"][arm]
            self.assertEqual((summary["assigned"], summary["successes"]), (6, 1))
            self.assertEqual(summary["observed_cost"], subtotal)
            self.assertEqual(summary["total_cost"],
                             None if any(m["pending"] for m in members) else subtotal)
        self.assertEqual([r["session"] for r in trials], [j["session"] for j in self.jobs])
        invoices, grants, views, inodes = [], {}, {}, set()
        for trial, job in zip(trials, self.jobs):
            diary = self.journal(job)
            session = job["session"]
            self.assertEqual(bool(diary["outcome"]["runtime"]), job["arm"] == "C")
            self.check_home(job, inodes)
            tokens = cost = 0
            turns = []
            measurements = []
            for record in diary["records"]:
                request = record["request"]
                if record["stage"] == "prepared":
                    self.assertIsNone(record["receipt"])
                    continue
                action = request["action"]
                self.assertNotIn(action, grants)
                grants[action] = session
                if request["kind"] == "tool":
                    self.assertIn(request["payload"]["op"], ("raw", "stack") if job["tools"] else ("raw",))
                    observation = record["receipt"]["result"]
                    raw = request["payload"]["op"] == "raw"
                    self.assertEqual("pixels" in observation, raw)
                    self.assertEqual("samples" in observation, not raw)
                    measurements.append(observation)
                if request["kind"] not in ("provider", "retry"):
                    continue
                view = request["payload"]
                turns.append(request)
                self.assertEqual("memory" in view, job["arm"] == "C")
                self.assertEqual(set(view) - {"memory"}, {"brief", "field", "operations",
                                 "turn", "observations", "remaining", "project"})
                self.assertEqual(view["field"]["input_sha256"], job["input_sha256"])
                self.assertEqual(view["observations"], measurements)
                self.assertNotIn(str(self.root), json.dumps(view))
                self.assertFalse({"arm", "scenario", "seed", "truth", "truth_sha256",
                                  "injected_flux", "label", "strategy", "session"}
                                 .intersection(keys(view)))
                self.assertNotIn(job["truth_sha256"], json.dumps(view))
                if record["stage"] == "claimed":
                    self.assertTrue(trial["pending"])
                    self.assertIsNone(record["receipt"])
                    self.assertIsNone(report["arms"][job["arm"]]["total_cost"])
                    continue
                invoices.append(action)
                count, price = self.check_bill(record["receipt"], request, session)
                tokens += count
                cost += price
            account = trial["accounting"]
            self.assertEqual(account["attempts"], len(turns))
            self.assertEqual(account["claims"], trial["actions"])
            if trial["success"]:
                from executor_resources import total
                delivered = total([r["receipt"]["usage"] for r in diary["records"]])
                self.assertEqual(trial["time_to_valid"], delivered["wall_seconds"])
                self.assertLessEqual(trial["time_to_valid"], trial["observed"]["wall_seconds"])
            else:
                self.assertEqual(trial["censored_at"], trial["observed"]["wall_seconds"])
            self.assertEqual(account["total_tokens"], None if trial["pending"] else tokens)
            self.assertEqual(account["total_cost"], None if trial["pending"] else cost)
            self.assertEqual(account["outstanding"] is not None, trial["pending"])
            if trial["pending"]:
                request = diary["records"][-1]["request"]
                self.assertEqual(account["outstanding"], {k: request[k] for k in ("kind", "action", "hold")})
            self.assertEqual(trial["verified_answer"] is not None, trial["success"])
            self.assertEqual(trial["projection"] is not None, job["arm"] == "C")
            self.assertEqual(trial["observed"]["tokens"], tokens)
            self.assertEqual(trial["observed"]["cost"], cost)
            if trial["success"]:
                views[job["arm"]] = turns[0]["payload"]
                self.assertEqual(turns[1]["kind"], "retry")
                self.assertEqual(turns[1]["retry_of"], turns[0]["action"])
                self.assertEqual(turns[1]["payload"], turns[0]["payload"])
        self.assertEqual(claims, grants)
        # One call reached the provider but lost its response. Another lost
        # the controller after claiming and before reaching the provider.
        self.assertEqual(len(calls), len(invoices) + 1)
        self.assertEqual(set(invoices), set(calls[:-1]))
        self.check_capabilities(views)
        self.check_replay(report)

    def check_capabilities(self, views):
        for name in ("brief", "field", "project", "observations"):
            self.assertEqual(views["A"][name], views["B"][name])
            self.assertEqual(views["B"][name], views["C"][name])
        a, b, c = (views[arm]["operations"] for arm in "ABC")
        self.assertNotIn("stack", a)
        self.assertIn("raw", a)
        self.assertEqual(b, dict(a, stack=b["stack"]))
        self.assertEqual(b, {k: v for k, v in c.items() if k not in ("plan", "abandon")})

    def check_replay(self, report):
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected child")), \
                patch.object(self.provider, "turn", side_effect=AssertionError("unexpected planner")), \
                patch("project.perform", side_effect=AssertionError("unexpected workspace dispatch")), \
                patch.object(self.fields, "windows", side_effect=AssertionError("raw worker")), \
                patch.object(self.fields, "observe", side_effect=AssertionError("unexpected worker")):
            for mode in ("verify", "resume", "verify", "resume"):
                self.assertEqual(self.execute(mode=mode), report)
            # Even byte-identical raw files cannot be exchanged between slots.
            one, two = (self.root / "private" / j["session"] / "raw.fits"
                        for j in self.jobs[:2])
            self.assertEqual(one.read_bytes(), two.read_bytes())
            temporary = self.root / "swap"

            def swap():
                one.rename(temporary)
                two.rename(one)
                temporary.rename(two)

            swap()
            with self.assertRaises(ValueError):
                self.execute(mode="verify")
            swap()
            self.assertEqual(self.execute(mode="verify"), report)
            first = self.root / "records" / self.jobs[0]["session"]
            state = read(first)
            state["records"][1]["receipt"]["usage"]["cost"] += 1
            for path in (first, first.with_suffix(".ledger")):
                path.write_text(json.dumps(state))
            for mode in ("verify", "resume"):
                with self.assertRaises(ValueError):
                    self.execute(mode=mode)
