"""Hash the inputs of a programmable job without changing legacy job semantics."""
from __future__ import annotations

from pathlib import Path

from sutramotion.engine.hashing import file_sha256, stable_hash
from sutramotion.jobs.cancellation import checkpoint

from .registry import read_manifest
from .render import fingerprint


def revision(project_dir: Path, project=None) -> str | None:
    manifest = read_manifest(project_dir)
    if manifest is None:
        return None
    if project is None:
        from sutramotion.compile.loader import load_project

        project, _, _, _ = load_project(project_dir)
    assets = [*sorted((project_dir / "media").glob("*")), *sorted((project_dir / "recordings").glob("*/*.wav"))]
    rig_path = project.avatar.get("rig")
    if rig_path:
        assets.extend(sorted((project_dir / rig_path).glob("*")))
    files = [project_dir / name for name in ("project.yaml", "storyboard.yaml", "motion/manifest.yaml", "takes.yaml")]
    files.extend(project_dir / name for name in (project.facts, project.lexicon, project.brand, *project.privacy.values()))
    root = project_dir.parents[1]
    files.extend([root / "config/formats.yaml", root / "web/assets/emblem.png", *assets])
    from .assets import sprite_paths

    for override in manifest.overrides.values():
        if override.sprite:
            files.extend(sprite_paths(project_dir, override.sprite))
    hashes = []
    for path in files:
        checkpoint()
        if path.is_file() and path.resolve().is_relative_to(root.resolve()):
            hashes.append((path.resolve().relative_to(root.resolve()).as_posix(), file_sha256(path)))
    visual_model = None
    if manifest.visual_review:
        from .assurance import model

        visual_model = model()
    return stable_hash({"files":hashes, "engine":fingerprint(), "visual_model":visual_model})
