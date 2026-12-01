from __future__ import annotations
from pathlib import Path
from typing import Any
from ruamel.yaml import YAML
from sutramotion.models.facts import FactSet
from sutramotion.models.lexicon import Lexicon
from sutramotion.models.project import Project
from sutramotion.models.storyboard import Storyboard


def load_yaml(path: Path) -> tuple[Any, str]:
    raw = path.read_text(encoding="utf-8")
    return YAML(typ="rt").load(raw), raw


def save_yaml(path: Path, value: Any) -> None:
    yaml = YAML(typ="rt"); yaml.preserve_quotes = True
    with path.open("w", encoding="utf-8") as output:
        yaml.dump(value, output)


def load_project(project_dir: Path) -> tuple[Project, Storyboard, FactSet, Lexicon]:
    project_dir = project_dir.resolve()
    raw_project, _ = load_yaml(project_dir / "project.yaml")
    project = Project.model_validate(raw_project)
    def project_file(name: str) -> Path:
        target = (project_dir / getattr(project, name)).resolve()
        if not target.is_file():
            raise FileNotFoundError(f"{name} file not found: {target}")
        return target
    storyboard_doc, _ = load_yaml(project_dir / "storyboard.yaml")
    facts_doc, _ = load_yaml(project_file("facts"))
    lexicon_doc, _ = load_yaml(project_file("lexicon"))
    storyboard = Storyboard.model_validate(storyboard_doc)
    facts = FactSet.model_validate(facts_doc)
    lexicon = Lexicon.model_validate(lexicon_doc or {})
    if project.fact_snapshot != facts.snapshot_id:
        raise ValueError(f"project fact_snapshot {project.fact_snapshot!r} does not match {facts.snapshot_id!r}")
    return project, storyboard, facts, lexicon
