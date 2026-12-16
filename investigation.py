"""Offline investigation controller for disposable JSON fixtures and generated FITS."""
from collections import Counter
from dataclasses import dataclass, field
import inspect
from pathlib import Path
import sys

import deployment
import executor
import executor_resources as meter
from executor_slot import PLANNING
from investigation_slot import BRIEF, MAX_STEPS, drive, operations
from ledger import file_digest
import preregistration
import project
import synthetic_fields
import transport


_SOURCES = executor._MODULES + (
    "investigation investigation_slot autonomy autonomy_fixture project synthetic_fields "
    "transport transport_fixture preregistration deployment").split()


def _implementation(component):
    """Bind the actual dependency, including subclasses sharing a public identity."""
    source = component if inspect.ismodule(component) or inspect.isclass(component) else type(component)
    name = source.__name__ if inspect.ismodule(source) else source.__module__ + "." + source.__qualname__
    path = inspect.getsourcefile(source)
    if not path:
        raise ValueError("unavailable dependency source")
    return dict(name=name, sha256=file_digest(path))


def _account(records, row):
    """Expose measured subtotals separately from any unresolved reservation."""
    claims = [r for r in records if r["stage"] != "prepared"]
    turns = [r for r in claims if r["request"]["kind"] in PLANNING]
    settled = [r["receipt"]["result"] for r in turns if r["stage"] == "settled"]
    usage = {k: sum(r["transport"]["usage"][k] for r in settled)
             for k in ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens")}
    measured = row["observed"]
    if (usage["input_tokens"] + usage["output_tokens"] != measured["tokens"]
            or sum(r["cost"] for r in settled) != measured["cost"]):
        raise ValueError("inconsistent turn ledger")
    unknown = [r["request"] for r in claims if r["stage"] != "settled"]
    if len(unknown) != int(row["pending"]):
        raise ValueError("unresolved reservation does not match outcome")
    pending = {k: unknown[0][k] for k in ("kind", "action", "hold")} if unknown else None
    return dict(claims=len(claims), attempts=len(turns), receipts=len(settled), observed_usage=usage,
                outstanding=pending, total_cost=None if pending else measured["cost"],
                total_tokens=None if pending else measured["tokens"])


def _projection(slot):
    """Publish only the counts from C after blind scoring, never participant text."""
    if not slot.harness:
        return None
    hypotheses = slot.memory["hypotheses"] if slot.memory else []
    return dict(hypotheses=len(hypotheses),
                assessments=dict(Counter(item["assessment"] for item in hypotheses)),
                status=dict(Counter(item["status"] for item in hypotheses)))


@dataclass(frozen=True)
class Dependencies:
    """Explicit Python injection only. Campaign documents never select executable code."""
    provider: object = field(default_factory=transport.Fixture)
    workspace: object = project
    mission: object = synthetic_fields

    def freeze(self, seed, adverse, nonce):
        spec = self.provider.identity()
        transport.validate_identity(spec)
        scenes, assignments = executor.schedule(seed, adverse, nonce, self)
        base = Path(__file__).resolve().parent
        sources = {key: file_digest(base / (key + ".py")) for key in _SOURCES}
        if (sources["transport_fixture"] != spec["cli_sha256"]
                or sources["autonomy_fixture"] != spec["policy_sha256"]):
            raise ValueError("changed disposable CLI sources")
        limits = meter.LIMITS.copy()
        manifest = dict(schema="offline-investigation.v1", seed=seed, adverse=adverse, nonce=nonce,
                        versions=[sys.version], brief=BRIEF, provider=spec, sources=sources,
                        limits=limits, steps=MAX_STEPS, preflight=meter.preflight(),
                        dependencies={k: _implementation(v) for k, v in vars(self).items()},
                        interfaces={arm: operations(self, arm) for arm in "ABC"},
                        assignments=assignments,
                        preregistration=preregistration.freeze(assignments, limits))
        manifest["deployment"] = deployment.exercise(manifest)
        return manifest, scenes

    def drive(self, *args, **options):
        return drive(self, *args, **options)

    def report(self, manifest, scenes, slots, journals):
        result = executor._report(self, manifest, scenes, slots, journals)
        for row, job, slot, journal in zip(result["trials"], manifest["assignments"], slots, journals):
            row.update(interventions=0, index=job["index"], input_sha256=job["input_sha256"],
                       steps=len(slot.history), measurements=len(slot.samples),
                       accounting=_account(journal.records, row), projection=_projection(slot),
                       verified_answer=slot.submission if row["success"] else None)
        result["statistics"] = preregistration.report(manifest["preregistration"], result["trials"])
        return result


def prepare(root, seed, *, adverse=False, deps=None):
    return executor.prepare(root, seed, adverse=adverse, deps=Dependencies() if deps is None else deps)


def execute(root, pin, *, deps=None, **options):
    return executor.execute(root, pin, deps=Dependencies() if deps is None else deps, **options)


if __name__ == "__main__":
    executor.main(Dependencies(), __doc__)
