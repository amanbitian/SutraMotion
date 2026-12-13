from __future__ import annotations

import json

from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.ai_editor import critic


def test_independent_critic_reports_output_timestamps_from_real_frames(tmp_path, monkeypatch):
    media = tmp_path / "export.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "color=c=blue:s=160x160:r=25:d=2", "-c:v", "libx264", "-threads", "2", str(media)],
               timeout=15)
    monkeypatch.setenv("SUTRAMOTION_EDITOR_REVIEW_MODEL", "local-critic")
    monkeypatch.setattr(critic.gateway, "status", lambda: {"connected": True, "models": [{"id": "local-critic"}]})
    bad_ids = False

    def response(provider, messages, _schema, **details):
        assert provider.model == "local-critic" and details["role"] == "editor-critic"
        content = messages[-1]["content"]
        assert sum(item["type"] == "image_url" for item in content) == 3
        first = json.loads(content[1]["text"])
        return json.dumps({"findings": [{"frame_id": "made-up" if bad_ids else first["frame_id"],
                                         "category": "composition", "note": "A single color fills the sampled frame.",
                                         "confidence": .9}]})

    monkeypatch.setattr(critic, "request_structured", response)
    observed = critic.review(media, tmp_path, {"duration_ms": 2000})
    assert observed["state"] == "reviewed"
    assert 150 <= observed["findings"][0]["output_ms"] <= 250
    bad_ids = True
    assert critic.review(media, tmp_path, {"duration_ms": 2000})["state"] == "unavailable"
