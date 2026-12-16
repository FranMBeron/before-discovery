"""Allocate fresh offline fixtures. This does not provide OS-level isolation."""
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import sys
from typing import Optional

from benchmark import preview, validate_preview
from fixture_tools import SyntheticTools


@dataclass(frozen=True)
class Allocation:
    root: Path
    home: Path
    scratch: Path
    cache: Path
    conversation: Path
    input_sha256: str
    tools: Optional[SyntheticTools]
    harness: bool
    _payload: str = field(repr=False)

    @property
    def inputs(self) -> dict:
        return json.loads(self._payload)


_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_PRIVATE = ("home", "scratch", "cache", "conversation")


@contextmanager
def _empty_parent(path):
    if ".." in path.parts:
        raise ValueError("expected a direct path to an empty parent")
    # macOS exposes temporary directories through these system aliases.
    if sys.platform == "darwin" and (path.is_relative_to("/var") or path.is_relative_to("/tmp")):
        path = Path("/private") / path.relative_to("/")
    with ExitStack() as opened:
        fd = None
        try:
            for part in path.parts:
                fd = os.open(part, _DIRECTORY, dir_fd=fd)
                opened.callback(os.close, fd)
        except OSError as exc:
            raise ValueError("expected an existing parent without symbolic links") from exc
        if os.listdir(fd):
            raise ValueError("refusing a nonempty allocation parent")
        yield fd


def allocate(plan: dict, parent: Path, inputs: dict, expected_sha256: str) -> dict[str, Allocation]:
    """Validate everything before creating private directories under an empty parent.

    The caller owns the temporary parent and its cleanup, including after I/O errors.
    No participant process is started and no other trial metadata is written.
    """
    validate_preview(plan)
    # Use canonical names and capabilities, never mutable caller-provided paths.
    jobs = preview(plan["seed"])["assignments"]
    frozen = deepcopy(inputs)
    verified = SyntheticTools(frozen)
    if type(expected_sha256) is not str or verified.input_sha256 != expected_sha256:
        raise ValueError("unexpected fixture hash")
    payload = json.dumps(frozen, sort_keys=True, separators=(",", ":"), allow_nan=False)
    parent = Path(parent).absolute()
    allocations = {}
    with _empty_parent(parent) as directory:
        for job in jobs:
            name = job["workspace"]
            root = parent / name
            os.mkdir(name, mode=0o700, dir_fd=directory)
            workspace = os.open(name, _DIRECTORY, dir_fd=directory)
            try:
                for private in _PRIVATE:
                    os.mkdir(private, mode=0o700, dir_fd=workspace)
            finally:
                os.close(workspace)
            allocations[name] = Allocation(
                root=root, **{key: root / key for key in _PRIVATE},
                input_sha256=expected_sha256, _payload=payload,
                tools=SyntheticTools(json.loads(payload)) if job["tools"] else None,
                harness=job["harness"],
            )
    return allocations
