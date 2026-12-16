"""Private, single-trial evidence and hypothesis selection for arm C."""
from dataclasses import asdict, dataclass, replace
import json
from typing import Iterator, Optional

from ledger import digest


def _text(value: str) -> None:
    if type(value) is not str or not value.strip():
        raise ValueError("expected nonempty text")
    value.encode("utf-8")


def _check_json(value) -> None:
    # JSON encoding silently converts tuples and non-string keys, which could
    # make two different artifacts appear identical after replay.
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise ValueError("expected string keys")
            key.encode("utf-8")
            _check_json(item)
    elif type(value) is list:
        for item in value:
            _check_json(item)
    elif type(value) is str:
        value.encode("utf-8")
    elif value is not None and type(value) not in (bool, int, float):
        raise ValueError("expected a JSON value")


def _artifact_digest(artifact: dict) -> str:
    if type(artifact) is not dict:
        raise ValueError("expected an artifact object")
    try:
        _check_json(artifact)
        return digest(artifact)
    except RecursionError as exc:
        raise ValueError("invalid JSON artifact") from exc


@dataclass(frozen=True)
class Observation:
    key: str
    summary: str
    artifact_sha256: str
    failed: bool


@dataclass(frozen=True)
class Hypothesis:
    key: str
    prediction: str
    refs: tuple[str, ...]
    supported: Optional[bool] = None
    resolution_refs: tuple[str, ...] = ()


class Memory:
    """Rebuild from one trial's ordered deltas. Full artifacts stay with the caller."""

    def __init__(self, trial_id: str):
        _text(trial_id)
        self._trial_id = trial_id
        self._by_key: dict[str, str] = {}
        self._evidence: dict[str, Observation] = {}
        self._hypotheses: dict[str, Hypothesis] = {}

    def observe(self, key: str, summary: str, artifact: dict, failed: bool = False) -> str:
        _text(key)
        _text(summary)
        if type(failed) is not bool:
            raise ValueError("expected a boolean failure flag")
        observation = Observation(key, summary, _artifact_digest(artifact), failed)
        ref = digest({"trial_id": self._trial_id, "observation": asdict(observation)})
        if key in self._by_key and self._by_key[key] != ref:
            raise ValueError("conflicting observation")
        self._by_key[key] = ref
        self._evidence[ref] = observation
        return ref

    def validate_refs(self, refs: list[str]) -> None:
        if type(refs) is not list or any(type(r) is not str or r not in self._evidence for r in refs):
            raise ValueError("expected a list of evidence references from this trial")
        if len(set(refs)) != len(refs):
            raise ValueError("duplicate evidence reference")

    def hypothesize(self, key: str, prediction: str, refs: list[str]) -> None:
        _text(key)
        _text(prediction)
        self.validate_refs(refs)
        prior = self._hypotheses.get(key)
        if prior is None:
            self._hypotheses[key] = Hypothesis(key, prediction, tuple(refs))
        elif prior.prediction != prediction or prior.refs != tuple(refs):
            raise ValueError("conflicting hypothesis")

    def resolve(self, key: str, supported: bool, refs: list[str]) -> None:
        _text(key)
        prior = self._hypotheses.get(key)
        if prior is None or type(supported) is not bool:
            raise ValueError("expected a known hypothesis and a boolean outcome")
        self.validate_refs(refs)
        if not any(not self._evidence[r].failed for r in refs):
            raise ValueError("resolution requires at least one successful observation")
        resolved = replace(prior, supported=supported, resolution_refs=tuple(refs))
        if prior.supported is not None and prior != resolved:
            raise ValueError("conflicting hypothesis resolution")
        self._hypotheses[key] = resolved

    def _records(self) -> Iterator[dict]:
        """Open predictions, their evidence, failures, remaining evidence, then closed work."""
        relevant = set()
        for hypothesis in reversed(self._hypotheses.values()):
            if hypothesis.supported is None:
                relevant.update(hypothesis.refs)
                yield {"type": "hypothesis", **asdict(hypothesis)}

        def priority(ref):
            if ref in relevant:
                return 0
            return 1 if self._evidence[ref].failed else 2

        # Stable sort preserves newest-first insertion order within each priority.
        for ref in sorted(reversed(self._evidence), key=priority):
            yield {"type": "observation", "ref": ref, **asdict(self._evidence[ref])}
        for hypothesis in reversed(self._hypotheses.values()):
            if hypothesis.supported is not None:
                yield {"type": "hypothesis", **asdict(hypothesis)}

    def context(self, max_bytes: int) -> str:
        """Pack complete JSON lines without splitting text or truncating references."""
        if type(max_bytes) is not int or max_bytes < 0:
            raise ValueError("expected a nonnegative byte limit")
        lines = []
        for record in self._records():
            if not max_bytes:
                break
            line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
            size = len(line.encode("utf-8")) + bool(lines)
            if size <= max_bytes:
                lines.append(line)
                max_bytes -= size
        return "\n".join(lines)
