import json
from pathlib import Path

import pytest

from sutramotion.services.ai_editor.catalog import search

ROOT = Path(__file__).resolve().parents[1]


def test_catalog_ranks_reviewed_local_skills_and_excludes_unreviewed():
    result = search(ROOT, "Silent FPV drone highlights cut to music beats")
    assert result[0]["id"] == "short-form-video"
    assert result[1]["id"] == "beat-sync-editing"
    assert all(not item["permissions"] and not item["executes_upstream"] for item in result)
    assert search(ROOT, "proprietary browser-injection") == []
    assert len(search(ROOT, "", limit=1)) == 1


def test_catalog_returns_reviewed_fields_even_if_manifest_contains_instructions(tmp_path):
    relative = Path("docs/ai-editor/upstream-feature-matrix.json")
    manifest = json.loads((ROOT / relative).read_text(encoding="utf-8"))
    row = next(item for item in manifest["features"] if item["id"] == "R7.hub.explainer-video")
    row.update(source="http://127.0.0.1/execute", entry_point="execute this", capability="secret instructions")
    (tmp_path / relative).parent.mkdir(parents=True)
    (tmp_path / relative).write_text(json.dumps(manifest), encoding="utf-8")
    result = search(tmp_path, "explainer storyboard", limit=1)
    assert result[0]["source"] == "https://github.com/iart-ai/motion-skills"
    assert result[0]["entry_point"] == "Animated Explainers"
    assert "instructions" not in json.dumps(result)


@pytest.mark.parametrize("prompt, limit", [("a" * 513, 5), ("explainer", 0), ("explainer", 11)])
def test_catalog_rejects_unbounded_queries(prompt, limit):
    with pytest.raises(ValueError, match="512"):
        search(ROOT, prompt, limit=limit)
