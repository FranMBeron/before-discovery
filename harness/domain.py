"""Trusted, deterministic domain policies. No participant-provided callbacks."""
import re
from typing import Protocol

from ledger import digest


class Domain(Protocol):
    version: str
    implementation_sha256: str

    def validate_prediction(self, name: str, prediction: object) -> None: ...

    def assess(self, prediction: object, result: dict) -> tuple[str, bool]: ...


def fingerprint(domain: Domain, registry) -> str:
    version = getattr(domain, "version", None)
    if type(version) is not str or not re.fullmatch(r"[a-z][a-z0-9_]*\.v[1-9][0-9]*", version):
        raise ValueError("expected a versioned domain")
    pins = [getattr(obj, "implementation_sha256", None) for obj in (domain, registry)]
    for pin in pins:
        if type(pin) is not str or not re.fullmatch("[a-f0-9]{64}", pin) or not int(pin, 16):
            raise ValueError("expected pinned domain and tool implementations")
    return digest([version, *pins])
