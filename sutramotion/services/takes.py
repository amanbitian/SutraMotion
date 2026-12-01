from __future__ import annotations

import hashlib
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from ruamel.yaml import YAML

from sutramotion.engine.locking import file_lock
from sutramotion.compile.compiler import compile_project
from sutramotion.compile.loader import load_project, save_yaml
from sutramotion.engine.hashing import file_sha256
from sutramotion.util.paths import rooted_path


def spoken_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def all_takes(project_dir: Path) -> dict:
    path = project_dir / "takes.yaml"
    return (YAML(typ="safe").load(path.read_text(encoding="utf-8")) or {}) if path.is_file() else {}


def take_rows(entry: dict | list | None) -> list[dict]:
    if isinstance(entry, list):
        return entry
    return [entry] if isinstance(entry, dict) and entry else []


def accepted_take(project_dir: Path, entry: dict | list | None, text: str,
                  provider: str) -> tuple[dict, Path] | None:
    for row in take_rows(entry):
        if not row.get("accepted", bool(row.get("accepted_by"))) or not row.get("accepted_by"):
            continue
        if row.get("provider") != provider or row.get("spoken_sha") != spoken_sha(text):
            continue
        if not isinstance(row.get("path"), str):
            continue
        try:
            path = rooted_path(project_dir, row["path"])
        except ValueError:
            continue
        if path.is_file() and row.get("sha256") and file_sha256(path) == row["sha256"]:
            return row, path
    return None


@contextmanager
def _lock(project_dir: Path):
    build = project_dir / "build"
    build.mkdir(exist_ok=True)
    with file_lock(build / ".takes.lock"):
        yield


def _save(project_dir: Path, values: dict) -> None:
    temp = project_dir / f".takes-{uuid4().hex}.yaml"
    try:
        save_yaml(temp, values)
        temp.replace(project_dir / "takes.yaml")
    finally:
        temp.unlink(missing_ok=True)


def next_take(project_dir: Path, scene_id: str, segment_id: str, provider: str,
              text: str, path: str) -> dict:
    with _lock(project_dir):
        takes = all_takes(project_dir)
        key = f"{scene_id}/{segment_id}"
        rows = take_rows(takes.get(key))
        take = {
            "take": max((int(row.get("take", 0)) for row in rows), default=0) + 1,
            "provider": provider, "spoken_sha": spoken_sha(text), "path": path, "accepted": False,
            "sha256": file_sha256(rooted_path(project_dir, path)),
        }
        takes[key] = [*rows, take]
        _save(project_dir, takes)
        return take


def current_segment(project_dir: Path, key: str) -> tuple[str, dict]:
    try:
        scene_id, segment_id = key.split("/")
    except ValueError as exc:
        raise ValueError("segment must be specified as scene/segment") from exc
    plan, issues = compile_project(project_dir, draft=True)
    if any(issue.severity == "error" for issue in issues):
        raise ValueError("fix the blocking script issues before generating or accepting a take")
    for scene in plan["scenes"]:
        if scene["id"] == scene_id:
            for segment in scene["segments"]:
                if segment["id"] == segment_id:
                    return scene_id, segment
    raise ValueError("segment not found")


def retake(project_dir: Path, key: str) -> dict:
    from sutramotion.nodes.scene_audio import synthesize_segment

    scene, segment = current_segment(project_dir, key)
    project, *_ = load_project(project_dir)
    destination = project_dir / "build" / "takes" / scene / segment["id"] / f"{uuid4().hex}.wav"
    voice = project.providers.tts.model_dump()
    try:
        provider, warnings = synthesize_segment(project_dir, scene, segment, voice, destination)
        text = segment["spoken_text"]
        result = next_take(project_dir, scene, segment["id"], provider, text,
                           str(destination.relative_to(project_dir)))
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return {**result, "warnings": warnings}


def accept_take(project_dir: Path, scene_id: str, segment_id: str, take_no: int,
                _text: str | None, accepted_by: str) -> dict:
    _, segment = current_segment(project_dir, f"{scene_id}/{segment_id}")
    with _lock(project_dir):
        takes = all_takes(project_dir)
        key = f"{scene_id}/{segment_id}"
        rows = take_rows(takes.get(key))
        match = next((row for row in rows if row.get("take") == take_no), None)
        if match is None:
            raise ValueError("take not found")
        if match.get("spoken_sha") != spoken_sha(segment["spoken_text"]):
            raise ValueError("take text is stale; generate a new take")
        path = rooted_path(project_dir, match["path"])
        if not path.is_file():
            raise ValueError("take audio does not exist")
        digest = file_sha256(path)
        if match.get("sha256") and match["sha256"] != digest:
            raise ValueError("take audio changed; generate a new take")
        match["sha256"] = digest
        for row in rows:
            row["accepted"] = row is match
            if row is not match:
                row.pop("accepted_by", None)
                row.pop("accepted_at", None)
        match["accepted_by"] = accepted_by
        match["accepted_at"] = datetime.now(UTC).isoformat()
        takes[key] = rows
        _save(project_dir, takes)
        return match
