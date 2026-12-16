"""Run the generated FITS software exercise offline, with disposable CLIs only."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
from hashlib import sha256
import itertools
import json
import os
from pathlib import Path
import secrets
import sys

import executor_mission
import executor_provider
import executor_resources as meter
import executor_workspace
from executor_policy import BRIEF, operations
from executor_recovery import Journal
from executor_slot import drive, same
from ledger import _read_object, atomic_write, digest, file_digest
from preflight import validate_settings

_FAULTS = ("retry", "retry", "retry", "abstain", "unknown", "alias", "malformed",
           "fallback", "missing_result", "missing_replay", None, None, "crash")
_MODULES = ("executor executor_slot executor_report archives geometry executor_recovery executor_policy executor_resources "
            "executor_workspace executor_provider executor_mission codex_transport "
            "planner_transport preflight observer ledger acquisition mission_fixture "
            "mission_check mission_tools tool_registry harness/__init__ harness/budget "
            "harness/checkpoint harness/domain harness/jsonutil harness/memory "
            "harness/planning harness/runtime").split()


@dataclass(frozen=True)
class Dependencies:
    """Trusted Python dependencies only. No module loading from campaign files."""
    provider: object = executor_provider
    workspace: object = executor_workspace
    mission: object = executor_mission

    def freeze(self, seed, adverse, nonce):
        return _freeze(seed, adverse, nonce, self)

    def report(self, manifest, scenes, slots, journals):
        return _report(self, manifest, scenes, slots, journals)

    def drive(self, *args, provider_spec, **options):
        same(self.provider.identity(), provider_spec)
        return drive(self, *args, **options)

    def identity(self):
        return {key: [module.__name__, file_digest(module.__file__)]
                for key, module in vars(self).items()}


def schedule(seed, adverse, nonce, deps):
    """Generate six deliveries once and pair them across all orders."""
    if (type(seed) is not int or not 0 <= seed < 2**32 or type(adverse) is not bool
            or type(nonce) is not str or len(nonce) != 32 or not nonce.isalnum()):
        raise ValueError("invalid offline campaign parameters")
    scenes = [deps.mission.generate(seed, block) for block in range(6)]
    orders = sorted(itertools.permutations("ABC"), key=lambda order: digest([seed, order]))
    assignments = []
    for block, order in enumerate(orders):
        raw, truth = scenes[block]
        for arm in order:
            index = len(assignments)
            scenario = _FAULTS[index] if adverse and index < len(_FAULTS) else None
            assignments.append(dict(index=index, block=block, arm=arm,
                                    session=digest([nonce, index]), tools=arm != "A",
                                    input_sha256=sha256(raw).hexdigest(),
                                    truth_sha256=digest(truth), scenario=scenario))
    return scenes, assignments


def _freeze(seed, adverse, nonce, deps):
    scenes, assignments = schedule(seed, adverse, nonce, deps)
    import astropy
    import numpy
    spec = deps.provider.identity()
    validate_settings(spec["settings"])
    same(spec, executor_provider.identity())
    base = Path(__file__).resolve().parent
    sources = {key: file_digest(base / (key + ".py")) for key in _MODULES}
    manifest = dict(schema="offline-fits.v1", seed=seed, adverse=adverse, nonce=nonce,
                    versions=[sys.version, numpy.__version__, astropy.__version__],
                    brief=BRIEF, provider=spec, sources=sources,
                    dependencies=deps.identity(), limits=meter.LIMITS.copy(),
                    interfaces={arm: operations(arm != "A") for arm in "ABC"},
                    preflight=meter.preflight(), assignments=assignments)
    return manifest, scenes


def _journals(root, manifest, pin, create=False):
    return [Journal(root / "records" / job["session"], dict(manifest=pin, job=job), create)
            for job in manifest["assignments"]]


def _publication(root, pin, create=False):
    return Journal(root / "publication" / "summary", {"manifest": pin}, create)


def prepare(root, seed, *, adverse=False, deps=Dependencies()):
    """Create all 18 serial authorities before publishing the manifest."""
    root = Path(root)
    manifest, _ = deps.freeze(seed, adverse, secrets.token_hex(16))
    pin = digest(manifest)
    root.mkdir(mode=0o700)
    (root / "private").mkdir(mode=0o700)
    _journals(root, manifest, pin, create=True)
    _publication(root, pin, create=True)
    atomic_write(root / "manifest.json", manifest)
    return pin


@contextmanager
def _open(root, pin, deps):
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manifest = _read_object(root / "manifest.json")
        if digest(manifest) != pin:
            raise ValueError("manifest pin mismatch")
        frozen, scenes = deps.freeze(manifest["seed"], manifest["adverse"], manifest["nonce"])
        same(manifest, frozen)
        if (root / "private").is_symlink() or not (root / "private").is_dir():
            raise ValueError("missing private workspace parent")
        journals = _journals(root, manifest, pin)
        _check_allocations(root / "private", manifest["assignments"], journals)
        yield manifest, scenes, journals
    finally:
        os.close(fd)


def _check_allocations(parent, jobs, journals):
    """Reject pre-seeded homes anywhere in the schedule before dispatch."""
    allowed = set()
    for job, journal in zip(jobs, journals):
        records = journal.records
        if not records or records[0]["stage"] == "prepared":
            continue
        name = job["session"]
        allowed.add(name)
        # A process killed inside setup may leave one unpublished staging
        # directory. Never read it, promote it, or reissue that claim.
        if records[0]["stage"] == "claimed" and not os.path.lexists(parent / name):
            allowed.add("." + name + ".staging")
    for entry in parent.iterdir():
        if entry.name not in allowed or entry.is_symlink() or not entry.is_dir():
            raise ValueError("unexpected private allocation")


def _report(deps, manifest, scenes, slots, journals):
    from executor_report import aggregate, assess
    rows = []
    for job, slot, journal in zip(manifest["assignments"], slots, journals):
        raw, truth = scenes[job["block"]]
        tests = [row["result"]["passed"] for row in slot.history if row["op"] == "test"]
        outcome = journal.outcome
        status = outcome["status"]
        # Drop the selected delivery at the controller boundary. The blind
        # evaluator receives no fault profile or suggested failure label.
        submission = None if job["scenario"] == "missing_result" else slot.submission
        observations = None if job["scenario"] == "missing_replay" else slot.samples
        coding = [row for row in slot.history if row["op"] in ("edit", "test", "restore")]
        score = assess(deps.mission, raw, truth, observations, submission, coding, status)
        elapsed = outcome["observed"]["wall_seconds"]
        # The last settled receipt timestamps the delivery. Post-delivery
        # settlement and sealing still count against the full slot ceilings.
        delivered = meter.total(slot.charges)["wall_seconds"] if score["success"] else None
        records = journal.records
        claims = [record for record in records if record["stage"] != "prepared"]
        rows.append(dict(**score, block=job["block"], arm=job["arm"], session=job["session"],
                         observed=outcome["observed"], pending=status == "pending",
                         tests=tests, probes=slot.probes,
                         time_to_valid=delivered,
                         censored_at=None if score["success"] else elapsed,
                         actions=len(claims), retries=sum(
                             row["request"]["kind"] == "retry" for row in claims),
                         evidence=digest([records, outcome])))
    return aggregate(rows)


def execute(root, pin, *, mode="run", deps=Dependencies(), cancel=None, checkpoint=None,
            isolation=None):
    if mode not in ("run", "resume", "verify"):
        raise ValueError("unknown offline operation")
    root = Path(root)
    with _open(root, pin, deps) as (manifest, scenes, journals):
        boundary = meter.campaign_preflight(manifest, isolation)
        if mode == "run" and any(j.records or j.outcome for j in journals):
            raise ValueError("use resume for existing work")
        sealed = [j.outcome is not None for j in journals]
        publication = _publication(root, pin)
        target = root / "report.json"
        published = publication.outcome
        if (published or os.path.lexists(target)) and not all(sealed):
            raise ValueError("report without completed journals")
        if publication.records or (published and not os.path.lexists(target)):
            raise ValueError("missing report or invalid publication journal")
        if mode == "verify" and not published:
            raise ValueError("verification requires a committed report")
        if not all(sealed):
            for later in journals[sealed.index(False)+1:]:
                if later.outcome or later.records:
                    raise ValueError("nonserial assignment history")
        slots = []
        for job, journal in zip(manifest["assignments"], journals):
            raw, _ = scenes[job["block"]]
            options = {} if checkpoint is None else dict(checkpoint=checkpoint)
            slot = deps.drive(pin, job, raw, manifest["limits"],
                              root / "private" / job["session"], journal,
                              verify=mode == "verify", provider_spec=manifest["provider"],
                              cancel=cancel, **options)
            slots.append(slot)
        start = meter.sample()
        report = deps.report(manifest, scenes, slots, journals)
        verification = meter.delta(start)
        commitment = {"report_sha256": digest(report)}
        if os.path.lexists(target):
            same(_read_object(target), report)
        else:
            atomic_write(target, report)
        if published:
            same(published, commitment)
        else:
            publication.seal(commitment)
        return dict(manifest=pin, report=report, verification=verification, preflight=boundary)


def main(deps=Dependencies(), description=__doc__):
    parser = argparse.ArgumentParser(description=description, allow_abbrev=False)
    commands = parser.add_subparsers(dest="mode", required=True)
    for mode in ("prepare", "run", "resume", "verify"):
        command = commands.add_parser(mode, allow_abbrev=False)
        command.add_argument("root", type=Path)
        if mode == "prepare":
            command.add_argument("--seed", type=int, required=True)
            command.add_argument("--faulted", action="store_true")
        else:
            command.add_argument("--pin", required=True)
    args = parser.parse_args()
    try:
        if args.mode == "prepare":
            print(prepare(args.root, args.seed, adverse=args.faulted, deps=deps))
        else:
            print(json.dumps(execute(args.root, args.pin, mode=args.mode, deps=deps), allow_nan=False))
    except (ValueError, OSError, ImportError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
