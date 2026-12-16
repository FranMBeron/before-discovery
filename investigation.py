"""Offline investigation controller for disposable JSON fixtures and generated FITS."""
from dataclasses import dataclass, field
import inspect
from pathlib import Path
import sys

import deployment
import executor
import executor_resources as meter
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
        for row, job, slot in zip(result["trials"], manifest["assignments"], slots):
            row.update(interventions=0, index=job["index"], input_sha256=job["input_sha256"],
                       steps=len(slot.history), measurements=len(slot.samples))
        result["statistics"] = preregistration.report(manifest["preregistration"], result["trials"])
        return result


def prepare(root, seed, *, adverse=False, deps=None):
    return executor.prepare(root, seed, adverse=adverse, deps=Dependencies() if deps is None else deps)


def execute(root, pin, *, deps=None, **options):
    return executor.execute(root, pin, deps=Dependencies() if deps is None else deps, **options)


if __name__ == "__main__":
    executor.main(Dependencies(), __doc__)
