from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from sutramotion.compile.compiler import compile_project, write_report
from sutramotion.compile.loader import load_project
from sutramotion.compile.planner import compile_plan
from sutramotion.models.facts import Evidence, Fact, FactSet
from sutramotion.models.project import Timing

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "projects" / "fixture_demo"


def test_strict_fact_model_rejects_unknown_keys() -> None:
    with pytest.raises(ValidationError):
        Fact.model_validate(
            {
                "id": "model.name",
                "value": "A",
                "display": "A",
                "kind": "concept",
                "status": "approved",
                "visibility": "public",
                "unexpected": "ignored?",
            }
        )


def test_fact_spoken_form_and_measured_evidence_are_checked() -> None:
    base = {
        "id": "model.size",
        "value": 7,
        "display": "seven",
        "kind": "concept",
        "status": "approved",
        "visibility": "public",
    }
    with pytest.raises(ValidationError):
        Fact.model_validate({**base, "spoken": "7"})
    with pytest.raises(ValidationError):
        Fact.model_validate({**base, "kind": "measured"})


def test_measured_fact_evidence_must_match_snapshot_checkpoint() -> None:
    fact = Fact(
        id="model.score",
        value=0.8,
        display="a score of zero point eight",
        kind="measured",
        status="approved",
        visibility="public",
        evidence=Evidence(type="eval_run", ref="run-1", checkpoint="other"),
    )
    with pytest.raises(ValidationError, match="checkpoint"):
        FactSet(
            snapshot_id="snap-1",
            checkpoint={"id": "wanted", "config_sha256": "a" * 64},
            facts=[fact],
        )


def test_project_timing_rejects_non_spec_fps_and_sample_rate() -> None:
    with pytest.raises(ValidationError):
        Timing(fps=25)
    with pytest.raises(ValidationError):
        Timing(sample_rate=44100)


def test_fixture_compiles_and_resolves_fact_display_and_spoken_forms() -> None:
    project, storyboard, factset, lexicon = load_project(FIXTURE)
    fact = Fact(
        id="studio.name",
        value="SutraMotion",
        display="SutraMotion Studio",
        spoken="Sutra Motion Studio",
        kind="concept",
        status="approved",
        visibility="public",
    )
    first = storyboard.scenes[0]
    first_segment = first.segments[0].model_copy(
        update={"text": "{{studio.name}} creates clear stories."}
    )
    updated_first = first.model_copy(update={"segments": [first_segment, *first.segments[1:]]})
    storyboard = storyboard.model_copy(update={"scenes": [updated_first, *storyboard.scenes[1:]]})
    factset = factset.model_copy(update={"facts": [fact]})
    plan, issues = compile_plan(project, storyboard, factset, lexicon, FIXTURE, draft=False)
    segment = plan["scenes"][0]["segments"][0]
    assert segment["display_text"] == "SutraMotion Studio creates clear stories."
    assert segment["spoken_text"] == "Sutra Motion Studio creates clear stories."
    assert not [issue for issue in issues if issue.severity == "error"]


def test_draft_fact_warns_and_internal_fact_still_blocks_render() -> None:
    project, storyboard, factset, lexicon = load_project(FIXTURE)
    segment = storyboard.scenes[0].segments[0].model_copy(update={"text": "{{studio.size}}"})
    scene = storyboard.scenes[0].model_copy(update={"segments": [segment, *storyboard.scenes[0].segments[1:]]})
    storyboard = storyboard.model_copy(update={"scenes": [scene, *storyboard.scenes[1:]]})
    fact = Fact(
        id="studio.size",
        value=3,
        display="three steps",
        spoken="three steps",
        kind="concept",
        status="draft",
        visibility="public",
    )
    plan, issues = compile_plan(
        project, storyboard, factset.model_copy(update={"facts": [fact]}), lexicon, FIXTURE, draft=True
    )
    assert plan["build_class"] == "draft"
    assert any(issue.code == "W_DRAFT_FACT" for issue in issues)

    internal = fact.model_copy(update={"status": "approved", "visibility": "internal"})
    _, issues = compile_plan(
        project, storyboard, factset.model_copy(update={"facts": [internal]}), lexicon, FIXTURE, draft=True
    )
    assert any(issue.code == "E_INTERNAL_FACT" and issue.severity == "error" for issue in issues)


def test_compiler_rejects_unfacted_digits_and_missing_template_cues() -> None:
    project, storyboard, factset, lexicon = load_project(FIXTURE)
    scene = storyboard.scenes[0]
    segment = scene.segments[0].model_copy(update={"text": "This version has 12 steps.", "cue": "unknown_cue"})
    updated = scene.model_copy(update={"segments": [segment, *scene.segments[1:]]})
    storyboard = storyboard.model_copy(update={"scenes": [updated, *storyboard.scenes[1:]]})
    _, issues = compile_plan(project, storyboard, factset, lexicon, FIXTURE, draft=True)
    codes = {issue.code for issue in issues}
    assert "E_RAW_NUMBER" in codes
    assert "E_CUE_MISSING" in codes
    assert "E_CUE_UNKNOWN" in codes


def test_compile_command_has_written_plan_and_claims_report() -> None:
    plan, issues = compile_project(FIXTURE, draft=True)
    write_report(FIXTURE, plan, issues)
    assert (FIXTURE / "build" / "compiled" / "plan.json").is_file()
    assert (FIXTURE / "build" / "compiled" / "claims_report.md").is_file()
