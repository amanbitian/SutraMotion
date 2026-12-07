from pathlib import Path

import pytest

from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services import presenter_composition


@pytest.mark.parametrize("layout", ["full", "side", "bubble"])
def test_composes_presenter_video(tmp_path, monkeypatch, layout):
    source = tmp_path / "presenter.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "color=blue:s=160x120:r=10:d=0.3", "-f", "lavfi", "-i",
                "sine=frequency=440:duration=0.3", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(source)])
    monkeypatch.setattr(presenter_composition, "rendered_asset", lambda *_: source)
    result = presenter_composition.render(tmp_path, "00000000-0000-0000-0000-000000000000",
                                          {"asset_id": "test", "layout": layout, "color": "#21162e"})
    assert result.is_file() and result.stat().st_size > 1000
    run_ffmpeg(["-i", str(result), "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"])


def test_invalid_composition_does_not_read_media(tmp_path, monkeypatch):
    monkeypatch.setattr(presenter_composition, "rendered_asset", lambda *_: pytest.fail("unexpected media access"))
    with pytest.raises(ValueError):
        presenter_composition.render(tmp_path, "x", {"layout": "unknown"})
