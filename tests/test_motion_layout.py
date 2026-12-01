from itertools import pairwise

from ruamel.yaml import YAML

from sutramotion.models.cuemap import CueMap, SegmentTiming
from sutramotion.nodes.visual import _frame_states, scene_layout, token_label


def test_token_labels_expose_whitespace_without_dropping_punctuation():
    assert token_label(" ") == "[space]"
    assert token_label(", ") == ", [space]"
    assert token_label("Bengaluru") == "Bengaluru"
    assert token_label("") == "[empty]"


def test_portrait_content_and_landscape_avatar_do_not_share_space():
    formats = YAML(typ="safe").load(open("config/formats.yaml", encoding="utf-8"))
    reel = formats["reel"]
    area, title, graphic = scene_layout(reel["width"], reel["height"], reel)
    assert area.top >= reel["content_band"][0]
    assert title.bottom < graphic.top < graphic.bottom < reel["caption_band"][0]
    wide = formats["youtube"]
    area, title, graphic = scene_layout(wide["width"], wide["height"], wide, has_avatar=True)
    assert title.bottom < graphic.top < graphic.bottom < wide["height"] - 400


def test_reveals_follow_narration_cues():
    timeline = CueMap(scene_id="stack", total_frames=90, cues={}, segments=[
        SegmentTiming(id="intro", cue="reveal_stack", start=9, frames=30, samples=48000),
        SegmentTiming(id="local", cue="highlight_local", start=45, frames=38, samples=60800),
    ])
    frames = list(_frame_states(timeline, timeline.total_frames))
    assert len(frames) == 90
    assert frames[8] == ("reveal_stack", 0)
    assert frames[21] == ("reveal_stack", 6)
    assert frames[44] == ("reveal_stack", 12)
    assert frames[45] == ("highlight_local", 0)


def test_film_reveal_eases_at_full_frame_rate_without_resetting_motion_at_a_cue():
    from sutramotion.nodes.visual import _film_frame_states

    timing = CueMap(scene_id="order", total_frames=115, cues={}, segments=[
        SegmentTiming(id="setup", cue="establish", start=9, frames=48, samples=76800),
        SegmentTiming(id="explain", cue="explain", start=62, frames=42, samples=67200),
    ])
    frames = list(_film_frame_states(timing, timing.total_frames))
    assert len(frames) == 115
    assert frames[9][:2] == ("establish", 0)
    assert frames[61][:2] == ("establish", 1)
    assert frames[62][:2] == ("explain", 0)
    assert 0 < frames[10][1] < frames[11][1] < frames[12][1]
    assert all(a[2] < b[2] for a, b in pairwise(frames))
    assert frames[-1][:2] == ("explain", 1)


def test_styled_caption_changes_color_without_resizing_words():
    from sutramotion.nodes.ass import render_ass

    words = [
        {"text": "Order", "start": 0, "end": 10, "segment_id": "setup"},
        {"text": "lunch", "start": 10, "end": 20, "segment_id": "setup"},
    ]
    captions = render_ass(words, width=1080, height=1920, animate_scale=False)
    assert r"\fsc" not in captions
    assert r"{\c&H" in captions
    assert r"{\r}" in captions


def test_story_callouts_follow_narration_position():
    from sutramotion.nodes.film_graphics import _callout

    beats = [
        {"cue": "establish", "at": 0., "text": "The rider arrives"},
        {"cue": "establish", "at": .5, "text": "Collect the bag"},
        {"cue": "explain", "at": .25, "text": "Mark it picked up"},
    ]
    assert _callout(["Fallback"], beats, "establish", .45) == ("The rider arrives", 1.)
    assert _callout(["Fallback"], beats, "establish", .6) == ("Collect the bag", 1.)
    assert _callout(["Fallback"], beats, "explain", .1) == ("Collect the bag", 1.)
    label, alpha = _callout(["Fallback"], beats, "explain", .26)
    assert label == "Mark it picked up"
    assert 0 < alpha < 1


def test_story_callouts_reject_ambiguous_timing():
    import pytest
    from pydantic import ValidationError

    from sutramotion.compile.planner import ExplainerParams

    with pytest.raises(ValidationError, match="ordered"):
        ExplainerParams.model_validate({
            "cards": ["Order"],
            "layout": "focus",
            "visual_beats": [
                {"cue": "explain", "at": .6, "text": "Food arrives"},
                {"cue": "establish", "at": .1, "text": "Start"},
            ],
        })
