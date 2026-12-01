from __future__ import annotations

import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from ruamel.yaml import YAML

from sutramotion.engine.locking import file_lock
from sutramotion.compile.loader import load_project, load_yaml
from sutramotion.compile.privacy import scan
from sutramotion.models.facts import FactSet
from sutramotion.services.projects import rooted_project


def _paths(root: Path, project_id: str) -> tuple[Path, Path]:
    directory = rooted_project(root, project_id)
    project, *_ = load_project(directory)
    path = (directory / project.facts).resolve()
    if not path.is_relative_to((root / "public_facts").resolve()):
        raise ValueError("project fact snapshot must be in public_facts")
    return directory, path


def public_facts(root: Path, project_id: str) -> dict:
    _, path = _paths(root, project_id)
    document = FactSet.model_validate(load_yaml(path)[0])
    return {"snapshot_id": document.snapshot_id, "checkpoint": document.checkpoint.id,
            "facts": [{key: value for key, value in fact.model_dump().items() if key != "evidence"}
                      for fact in document.facts if fact.visibility == "public"]}


def approve_fact(root: Path, project_id: str, fact_id: str, checkpoint: str) -> dict:
    _, path = _paths(root, project_id)
    with file_lock(path.with_suffix(".lock")):
        doc, _ = load_yaml(path)
        facts = FactSet.model_validate(doc)
        if checkpoint != facts.checkpoint.id or not re.fullmatch(r"[0-9a-fA-F]{64}", facts.checkpoint.config_sha256):
            raise ValueError("verify an identified checkpoint and its config checksum first")
        if not int(facts.checkpoint.config_sha256, 16):
            raise ValueError("the checkpoint config checksum is still a placeholder")
        fact = facts.by_id().get(fact_id)
        if fact is None or fact.visibility != "public":
            raise ValueError("public fact not found")
        if fact.kind in {"measured", "implemented"} and (not fact.evidence or not fact.evidence.ref):
            raise ValueError("an implementation or measured fact requires evidence")
        if scan(fact.display + " " + (fact.spoken or ""), root=root):
            raise ValueError("the fact did not pass the privacy review")
        for item in doc["facts"]:
            if item["id"] == fact_id:
                item["status"] = "approved"
                break
        yaml = YAML(typ="rt")
        with NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8") as stream:
            temporary = Path(stream.name)
            try:
                yaml.dump(doc, stream)
                stream.flush()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
    return {"id": fact_id, "status": "approved", "snapshot_id": facts.snapshot_id}
