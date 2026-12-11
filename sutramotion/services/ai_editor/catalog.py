"""Search a local, reviewed subset of the source-audit catalog."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Skill:
    feature: str
    label: str
    category: str
    keywords: frozenset[str]
    entry_point: str
    tests: tuple[str, ...]


REVIEWED = (
    Skill("R7.hub.explainer-video", "Narrated explainer", "explainer",
          frozenset({"explainer", "teach", "educational", "narration", "storyboard", "science"}),
          "Animated Explainers", ("test_threejs_renderer_draws_a_clip",)),
    Skill("R7.hub.motion-art-direction", "Scene pacing and motion direction", "motion graphics",
          frozenset({"pacing", "composition", "design", "direction", "motion", "animation"}),
          "Programmable Motion", ("test_real_browser_scene_with_random_access_qa",)),
    Skill("R7.hub.animation-principles", "Easing and timing", "motion graphics",
          frozenset({"easing", "keyframes", "timing", "animation", "motion", "movement"}),
          "Programmable Motion", ("test_real_browser_scene_with_random_access_qa",)),
    Skill("R7.explainer-video-skills.diagram-animation", "Timed diagrams", "explainer",
          frozenset({"diagram", "diagrams", "process", "nodes", "connectors", "educational"}),
          "Animated Explainers", ("test_threejs_renderer_draws_a_clip",)),
    Skill("R7.explainer-video-skills.isometric-animation", "Isometric scenes", "motion graphics",
          frozenset({"isometric", "3d", "diagram", "diagrammatic", "exploded", "blocks"}),
          "Programmable Motion", ("test_real_browser_scene_with_random_access_qa",)),
    Skill("R7.webgl-animation-skills.threejs-animation", "Three.js scene animation", "motion graphics",
          frozenset({"threejs", "3d", "camera", "scene", "lighting", "geometry", "webgl"}),
          "Animated Explainers", ("test_threejs_renderer_draws_a_clip",)),
    Skill("R7.motion-design-skills.beat-sync-editing", "Audio onset analysis", "editing",
          frozenset({"beat", "beats", "music", "tempo", "onset", "rhythm", "sound"}),
          "AI Video Editor audio analysis", ("test_beat_analysis_finds_synthetic_onsets",)),
    Skill("R7.tiktok-video-skills.short-form-video", "Visual highlights", "shorts",
          frozenset({"shorts", "reel", "reels", "highlights", "action", "drone", "fpv", "silent"}),
          "AI Video Editor highlight analysis", ("test_silent_motion_analysis_has_decoded_evidence_and_bounded_timeline",)),
)
TOKEN = re.compile(r"[a-z0-9]+")
COMMIT = re.compile(r"[0-9a-f]{40}")
PACK = re.compile(r"[a-z0-9-]+")
MAX_MANIFEST_BYTES = 1_048_576


def search(root: Path, prompt: str, *, limit: int = 5) -> list[dict]:
    """Return reviewed local counterparts from installed metadata. Blank search lists entries."""
    if len(prompt) > 512 or type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("Limit the catalog query to 512 characters and one to ten results")
    with (root / "docs" / "ai-editor" / "upstream-feature-matrix.json").open("rb") as stream:
        contents = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(contents) > MAX_MANIFEST_BYTES:
        raise ValueError("The installed skill metadata exceeds its size limit")
    manifest = json.loads(contents)
    if manifest.get("schema_version") != 1:
        raise ValueError("The installed skill metadata uses an unsupported version")
    repository = next((item for item in manifest["repositories"] if item["id"] == "R7"), {})
    version = repository.get("source_commit") or ""
    if not COMMIT.fullmatch(version) or repository.get("license") != "MIT":
        raise ValueError("The installed Motion Skills source metadata failed validation")
    reviewed = {row["id"]: row for row in manifest["features"] if row["repository"] == "R7"}
    packs = {row["id"]: row for row in manifest["motion_skill_packs"]}
    terms = set(TOKEN.findall(prompt.lower())[:40])
    matches = []
    for skill in REVIEWED:
        row = reviewed.get(skill.feature, {})
        score = len(terms & skill.keywords)
        if row.get("status") not in {"native", "adapted"} or (terms and not score):
            continue
        pack = row.get("pack")
        name = skill.feature.rsplit(".", 1)[-1]
        if pack:
            if not PACK.fullmatch(pack) or name not in packs.get(pack, {}).get("inventory", []):
                continue
            source = f"https://github.com/iart-ai/{pack}"
            commit = packs[pack].get("source_commit") or ""
        else:
            source, commit = "https://github.com/iart-ai/motion-skills", version
        matches.append((score, skill.feature, {
            "id": name, "feature_id": skill.feature, "label": skill.label, "category": skill.category,
            "source": source, "source_commit": commit if COMMIT.fullmatch(commit) else None,
            "license": "MIT", "review_state": "local-counterpart-reviewed", "tests": list(skill.tests),
            "entry_point": skill.entry_point, "permissions": [], "network": False, "executes_upstream": False,
        }))
    matches.sort(key=lambda match: (-match[0], match[1]))
    return [result for _, _, result in matches[:limit]]
