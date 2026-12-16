"""Frozen invented coding tasks only. No external input or live provider path."""
from hashlib import sha256
from dataclasses import dataclass
import json
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory
import time

from agent_control import BASE, TOOLS, RUNTIME, Trial, action_id, files_for
from agent_audit import assess
from evaluator import aggregate
from campaign import build_campaign, synthetic_evidence, validate_campaign, verify_receipts
from controller import _ROUTES
from harness.domain import fingerprint
from ledger import digest, DurableSnapshot
from offline_process import Meter, encode
from sky_task import SkyDomain
from synthetic_sky import make_scene, sky_tools


BRIEF = ("Five 25x25 planes. Integer centers (10+i,12) at i=0..4. Edit and test "
         "flux/uncertainty. Use 3x3 patches and median background. Compare the supplied "
         "track with both two-pixel neighbors. If one supports another measurement, "
         "report its four-pixel side and the central control at threshold 15.")
SETTINGS = dict(provider="openai", revision="gpt-6.3-astra-2001-01-01", effort="high",
                tier="standard", context_window=8192, fallback=False,
                sampling=dict(temperature=0, top_p=1., seed=None), unobservable=["seed"])
LIMITS = dict(tokens=64, wall_seconds=120, cpu_seconds=120, gpu_seconds=0,
              cost=64, memory_bytes=2**30, data_bytes=2**20)
EXTERNAL = ("agent_audit.py", "agent_control.py", "offline_campaign.py", "campaign.py", "observer.py", "controller.py",
            "dispatch_ledger.py", "offline_process.py", "evaluator.py", "sky_check.py", "preflight.py")


def _sources():
    root = Path(__file__).resolve().parent
    files = {}
    for name in BASE + TOOLS + RUNTIME + EXTERNAL:
        path = root / name
        if path.resolve() != path or not path.is_file():
            raise ValueError("expected regular source file")
        files[name] = path.read_bytes()
    return files


class Fixture:
    def __init__(self, seed, dx, nonce):
        if type(seed) is not int or not 0 <= seed < 2**32:
            raise ValueError("expected an unsigned seed")
        if dx is not None and (type(dx) is not int or dx not in (-4, 4)):
            raise ValueError("expected generated side or empty scene")
        self.scene = make_scene(seed, injected=dx is not None, dx=dx or 0, flux=60.)
        self.image = _sources()
        self.tools, self.domain = sky_tools(self.scene), SkyDomain()
        hashes = {k: sha256(v).hexdigest() for k, v in self.image.items()}
        self._image_sha256 = digest(hashes)
        harness = encode({k: hashes[k] for k in RUNTIME})
        self.artifacts = dict(
            brief=BRIEF.encode(), raw_inputs=encode(self.scene), task=b"coding-offset.v1",
            image=encode(dict(sources=hashes, python=sys.version, interpreter=sys.platform)),
            tools=self.image["synthetic_sky.py"], domain=self.image["sky_task.py"],
            evaluator=encode([hashes["evaluator.py"], hashes["sky_check.py"]]),
            rules=encode(dict(threshold=15, control=0, probes=[2, -2], followup=4, support=3)),
            labels=encode(dict(dx=dx)), harness=harness, provider=self.image["agent_double.py"],
            schema=self.image["agent_session.py"], device=b"synthetic-cpu-only",
            storage=b"fresh-private-local", network=b"offline-fixtures-only")
        self.spec = build_campaign(seed, LIMITS, SETTINGS, self.artifacts, self.tools, self.domain,
                                   harness_commit=sha256(harness).hexdigest(), nonce=nonce)
        self.pin = digest(self.spec)

    def request(self, job, evidence):
        return dict(brief=BRIEF, inputs=self.scene, input_sha256=self.tools.input_sha256,
                    session=evidence["session"], protocol_sha256=self.pin,
                    limits=self.spec["limits"].copy(), route=_ROUTES[job["arm"]])

    def prepare(self, root):
        parent = root / "slots"
        parent.mkdir(mode=0o700)
        evidence = synthetic_evidence(self.spec, parent)
        pin = digest(evidence)
        frozen = validate_campaign(self.spec, self.pin, self.artifacts, self.tools, self.domain,
                                   evidence, pin, parent=parent)
        schedule = DurableSnapshot(root / "assignments.json", lambda previous, current: False)
        with schedule.locked(create=True) as fd:
            schedule.write(fd, dict(campaign=frozen.manifest, evidence=evidence), None)
        self._evidence_pin = pin
        self._schedule = schedule
        return schedule, evidence, pin

    def run_slot(self, job, evidence, root, fault=None):
        # Recheck the durable allocation and mutable source buffers at each
        # dispatch, including callers that exercise one slot directly.
        verify_receipts(self.spec, self.pin, evidence, self._evidence_pin)
        with self._schedule.locked() as fd:
            saved = self._schedule.read(fd)
            verify_receipts(saved["campaign"], self.pin, saved["evidence"], self._evidence_pin)
        if (digest({k: sha256(v).hexdigest() for k, v in self.image.items()}) != self._image_sha256
                or digest(self.scene) != self.spec["artifacts"]["raw_inputs"]
                or not any(digest(job) == digest(j) for j in self.spec["assignments"])):
            raise ValueError("fixture or allocation changed since freeze")
        slot = job["workspace"]
        probe = evidence["slots"][slot]
        request = self.request(job, probe)
        if (sha256(request["brief"].encode()).hexdigest() != self.spec["artifacts"]["brief"]
                or digest(request["inputs"]) != self.spec["artifacts"]["raw_inputs"]
                or request["input_sha256"] != self.spec["artifacts"]["raw_inputs"]
                or request["protocol_sha256"] != self.pin
                or digest(request["limits"]) != digest(self.spec["limits"])):
            raise ValueError("request drift")
        trial = Trial(job, request, self.image, probe,
                      root / "slots" / slot, root / ("book-" + slot), fault=fault)
        return trial.run()


@dataclass(frozen=True)
class Anchors:
    """Held independently by the exporting controller. Never stage in a worker."""
    manifest: str
    evidence: str
    snapshot: str


def _fault(job, adverse):
    if type(adverse) is not bool:
        raise ValueError("expected a fixture switch")
    # Prespecified by matched block, independent of order and scores.
    cases = {"A": ("omitted", "contaminated", "cancel", "timeout", "retry", None),
             "B": ("retry", "unknown", "partial", "missing_replay", None, None),
             "C": ("prepared", "recorded", "settled", None, "claimed", "lost")}
    return cases[job["arm"]][job["block"]] if adverse else None


def _validate_row(fixture, job, slot, row, prior):
    if (row.keys() != {"workspace", "session", "status", "terminal_cause", "start", "deadline",
                      "generation", "records", "elapsed", "tail", "submission_seconds", "verification",
                      "checkpoint"}
            or job["workspace"] != row["workspace"] or slot["session"] != row["session"]
            or type(row["start"]) is not float or row["start"] < prior
            or row["deadline"] != row["start"] + fixture.spec["limits"]["wall_seconds"]
            or type(row["elapsed"]) is not float or not row["elapsed"] > 0
            or type(row["generation"]) is not int or row["generation"] not in (0, 1)
            or row["verification"].keys() != {"cpu_seconds", "wall_seconds"}
            or any(type(v) is not float or v < 0 for v in row["verification"].values())):
        raise ValueError("invalid or overlapping assignment")
    request = fixture.request(job, slot)
    if job["harness"] and row["status"] in ("ok", "abstention"):
        policy = dict(steps=4, context_bytes=4096, planning_tokens=2)
        binding = digest(["runtime-v4", fixture.pin, fixture.spec["registry_sha256"],
                          fingerprint(fixture.domain, fixture.tools), policy])
        if (type(row["checkpoint"]) is not str or len(row["checkpoint"]) > 131072
                or json.loads(row["checkpoint"])["protocol_sha256"] != binding):
            raise ValueError("private checkpoint differs from frozen protocol")
    for key, expected in Meter.charge("orchestration").items():
        if type(row["tail"].get(key)) is not int or row["tail"][key] != expected:
            raise ValueError("unexpected non-resource closeout charge")
    for index, record in enumerate(row["records"]):
        kind, payload = record["kind"], record["payload"]
        if (action_id(row["session"], index, kind, payload) != record["action"]
                or kind == "tool" and not job["tools"]
                or "claim" in payload and not job["harness"]):
            raise ValueError("foreign action or capability")
        if index == 0:
            if kind != "setup" or payload != {"request_sha256": digest(request)}:
                raise ValueError("missing request binding")
            if record["settled"] and record["receipt"]["result"] != {
                    "sources": sorted(files_for(job, fixture.image))}:
                raise ValueError("changed staged image")
        if record["settled"]:
            for key, value in Meter.charge(kind).items():
                actual = record["receipt"]["usage"][key]
                if type(actual) is not int or actual != value:
                    raise ValueError("incorrect fixture charge")
    return request


def _score(fixture, evidence, rows, dx, adverse):
    jobs = fixture.spec["assignments"]
    if type(rows) is not list or len(rows) != 18:
        raise ValueError("expected all eighteen assignments")
    scores = {}
    end = 0
    for job, row in zip(jobs, rows):
        workspace = job["workspace"]
        fault = _fault(job, adverse)
        request = _validate_row(fixture, job, evidence["slots"][workspace], row, end)
        end = row["start"] + row["elapsed"] + row["verification"]["wall_seconds"]
        score = assess(request, row, dx is not None, missing_replay=fault == "missing_replay")
        # Simulate losing a result after dispatch. Retain the external cost
        # ledger, withhold the entire missing score from matched aggregation.
        if fault != "omitted":
            scores[workspace] = score
    summary = aggregate(jobs, scores)
    # The blinded evaluator cannot infer spend from an absent submission.
    # Reconcile confirmed expenses from the controller even for those slots.
    costs = {}
    for arm, stats in summary["arms"].items():
        amount = missing = pending = 0
        for job, row in zip(jobs, rows):
            if job["arm"] != arm:
                continue
            for action in row["records"]:
                if not action["settled"]:
                    pending += 1
                    continue
                cost = action["receipt"]["usage"]["cost"]
                amount += cost
                if job["workspace"] not in scores:
                    missing += cost
        costs[arm] = dict(
            assigned=stats["assigned"], confirmed_cost=amount, missing_score_cost=missing,
            unsettled_actions=pending, total_cost=None if pending else amount,
            cost_per_assigned=None if pending else amount/stats["assigned"],
            cost_per_success=None if pending or not stats["successes"] else amount/stats["successes"])
    return dict(summary, controller_costs=costs)


def exercise(seed, dx, *, adverse=False):
    """Exercise a full generated cycle. Return a snapshot and separate replay pins."""
    if type(adverse) is not bool:
        raise ValueError("expected a fixture switch")
    with TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        start, cpu = time.monotonic(), time.thread_time()
        fixture = Fixture(seed, dx, secrets.token_hex(32))
        _, evidence, pin = fixture.prepare(root)
        prep = dict(wall_seconds=time.monotonic()-start, cpu_seconds=time.thread_time()-cpu)
        rows = []
        for job in fixture.spec["assignments"]:
            rows.append(fixture.run_slot(job, evidence, root, _fault(job, adverse)))
        start, cpu = time.monotonic(), time.thread_time()
        summary = _score(fixture, evidence, rows, dx, adverse)
        scoring = dict(wall_seconds=time.monotonic()-start, cpu_seconds=time.thread_time()-cpu)
        snapshot = dict(mode="offline-coding.v1", live_ready=False, campaign=fixture.spec,
                        evidence=evidence, adverse=adverse, rows=rows, preparation=prep,
                        evaluation=scoring, summary=summary)
        return snapshot, Anchors(fixture.pin, pin, digest(snapshot))


def verify(snapshot, anchors, seed, dx, *, adverse=False):
    """No process creation, proposal generation, tool execution or path from the snapshot."""
    try:
        if (type(anchors) is not Anchors or digest(snapshot) != anchors.snapshot
                or snapshot["adverse"] is not adverse):
            raise ValueError("snapshot differs from independent commitment")
        spec, evidence = snapshot["campaign"], snapshot["evidence"]
        verify_receipts(spec, anchors.manifest, evidence, anchors.evidence)
        fixture = Fixture(seed, dx, spec["nonce"])
        if fixture.pin != anchors.manifest:
            raise ValueError("source, task, labels or assignment drift")
        summary = _score(fixture, evidence, snapshot["rows"], dx, adverse)
        expected = dict(mode="offline-coding.v1", live_ready=False, campaign=fixture.spec,
                        evidence=evidence, adverse=adverse, rows=snapshot["rows"],
                        preparation=snapshot["preparation"], evaluation=snapshot["evaluation"],
                        summary=summary)
        if digest(expected) != anchors.snapshot:
            raise ValueError("inconsistent assignment summary")
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError, RecursionError,
            StopIteration) as error:
        raise ValueError("invalid coding snapshot") from error
