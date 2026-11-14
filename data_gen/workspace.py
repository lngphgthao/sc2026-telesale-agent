"""Đường dẫn nguồn thiết kế, artifact và dataset theo phiên bản."""

from __future__ import annotations

import re
from functools import wraps
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Concatenate, ParamSpec, TypeVar

from .config import BRIEFS_DIR, OUTPUT_DIR, WORKSPACE_DIR
from .storage import dataset_lock


P = ParamSpec("P")
T = TypeVar("T")


def serialized(function: Callable[Concatenate[Workspace, P], T]) -> Callable[Concatenate[Workspace, P], T]:
    """Một process thay đổi một phiên bản tại một thời điểm."""
    @wraps(function)
    def locked(workspace: Workspace, *args: P.args, **kwargs: P.kwargs) -> T:
        with dataset_lock(workspace.output):
            return function(workspace, *args, **kwargs)
    return locked


@dataclass(frozen=True)
class Workspace:
    """Một phiên bản output có workspace và run artifact riêng."""

    briefs: Path = BRIEFS_DIR
    output: Path = OUTPUT_DIR
    root: Path | None = None
    run_id: str = "generation"

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[\w-]+", self.run_id):
            raise ValueError("run_id chỉ nhận chữ, số, dấu gạch ngang hoặc gạch dưới")
        root = self.root
        if root is None:
            root = (WORKSPACE_DIR if self.output.resolve() == OUTPUT_DIR.resolve()
                    else self.output.parent / "dataset-workspace")
        object.__setattr__(self, "root", root.resolve())

    def brief_path(self, scenario_id: str) -> Path:
        if not re.fullmatch(r"SC-\d{3}", scenario_id):
            raise ValueError("ID phải có dạng SC-NNN, không chứa đường dẫn")
        return self.briefs / f"{scenario_id}.json"

    @property
    def artifacts(self) -> Path:
        return self.root / "artifacts" / f"{self.output.name}-{self.run_id}"

    @property
    def packs(self) -> Path:
        return self.artifacts / "fact-packs"

    @property
    def raw(self) -> Path:
        return self.artifacts / "customer-turns"

    @property
    def agent_raw(self) -> Path:
        return self.artifacts / "agent-replies"

    @property
    def metadata(self) -> Path:
        return self.artifacts / "metadata"

    @property
    def manifest(self) -> Path:
        return self.artifacts / "generation.jsonl"

    @property
    def reports(self) -> Path:
        return self.root / "reports" / self.output.name

    @property
    def ledger(self) -> Path:
        return self.root / "reviews" / self.output.name / "decisions.jsonl"

    @property
    def frozen(self) -> Path:
        return self.output / "manifests/frozen-manifest.json"

    @property
    def scenarios(self) -> Path:
        return self.output / "c4-evaluation-scenarios/pending"

    @property
    def accepted_scenarios(self) -> Path:
        return self.output / "c4-evaluation-scenarios/accepted"

    @property
    def transcripts(self) -> Path:
        return self.output / "c1-conversations/pending"

    @property
    def accepted_transcripts(self) -> Path:
        return self.output / "c1-conversations/accepted"

    def scenario_path(self, identifier: str) -> Path:
        self.brief_path(identifier)
        accepted = self.accepted_scenarios / f"{identifier}.json"
        return accepted if accepted.exists() else self.scenarios / accepted.name

    def transcript_path(self, identifier: str) -> Path:
        if not re.fullmatch(r"SC-\d{3}_call_\d+", identifier):
            raise ValueError("Transcript ID phải là SC-NNN_call_n")
        accepted = self.accepted_transcripts / f"{identifier}.json"
        return accepted if accepted.exists() else self.transcripts / accepted.name

    def files(self, stage: str) -> list[Path]:
        if stage not in {"scenario", "transcript"}:
            raise ValueError("Stage phải là scenario hoặc transcript")
        directories = ((self.scenarios, self.accepted_scenarios) if stage == "scenario"
                       else (self.transcripts, self.accepted_transcripts))
        paths: dict[str, Path] = {}
        for directory in directories:
            for path in sorted(directory.glob("SC-*.json")):
                if path.stem in paths:
                    raise ValueError(f"Artifact trùng pending/accepted: {path.stem}")
                paths[path.stem] = path
        return [paths[key] for key in sorted(paths)]
