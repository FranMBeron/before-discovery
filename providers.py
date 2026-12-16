"""One opt-in provider for planning. The science path never calls a model."""
import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Plan:
    background: str
    rationale: str

    def __post_init__(self):
        if self.background not in ("mean", "median"):
            raise ValueError("unsupported background estimator")
        if not isinstance(self.rationale, str) or not 1 <= len(self.rationale.strip()) <= 800:
            raise ValueError("invalid rationale")


class Planner(Protocol):
    def propose(self, brief: str) -> Plan:
        """Propose a bounded experiment. No file access required."""
        ...


class OpenAIPlanner:
    """Use the official local Codex CLI with its existing authentication."""
    def propose(self, brief: str) -> Plan:
        schema = {
            "type": "object", "additionalProperties": False,
            "properties": {
                "background": {"type": "string", "enum": ["mean", "median"]},
                "rationale": {"type": "string"},
            },
            "required": ["background", "rationale"],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
            subprocess.run(
                ["codex", "exec", "--ephemeral", "--sandbox", "read-only",
                 "--ignore-user-config", "--skip-git-repo-check",
                 "--output-schema", "schema.json", "-o", "proposal.json", "-"],
                input=brief, text=True, cwd=path, check=True, timeout=180,
                stdout=subprocess.DEVNULL,
            )
            return Plan(**json.loads((path / "proposal.json").read_text(encoding="utf-8")))
