from __future__ import annotations
import re
import hashlib
import math
from pathlib import Path
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sutramotion.engine.hashing import stable_hash
from sutramotion.models.facts import Fact, FactSet
from sutramotion.models.plan import Issue
from sutramotion.models.project import Project
from sutramotion.models.storyboard import Scene, Storyboard
from sutramotion.models.lexicon import Lexicon
from .lint import COMPARISON, NAME_WITH_DIGITS, NUMBER_WORD_ALLOW, NUMBER_WORDS, PARAM_REF, PLACEHOLDER, RAW_NUMBER, TENSE_FOR_KIND
from .privacy import load_denylist, scan


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TitleParams(Params):
    title: str | None = None
    subtitle: str | None = None


class ModelScaleParams(Params):
    items: list[dict[str, Any]] = Field(min_length=1)
    scale: str = "log"
    highlight: str


class TokenizationParams(Params):
    sentence: str
    tokens: list[str]
    token_ids: list[int] | None = None
    synthetic: bool

    @model_validator(mode="after")
    def synthetic_matches(self) -> TokenizationParams:
        if not self.synthetic:
            raise ValueError("Tokenization requires synthetic: true")
        if "".join(self.tokens).replace(" ", "") != self.sentence.replace(" ", ""):
            raise ValueError("tokens must concatenate to the sentence")
        if self.token_ids is not None and len(self.token_ids) != len(self.tokens):
            raise ValueError("token_ids length must match tokens")
        return self


class TransformerParams(Params):
    total_layers: int = Field(gt=0)
    local_layers: int = Field(ge=0)
    global_layers: int = Field(ge=0)
    pattern: list[str] | None = None
    window_tokens: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def layer_counts(self) -> TransformerParams:
        if self.local_layers + self.global_layers != self.total_layers:
            raise ValueError("local_layers + global_layers must equal total_layers")
        if self.pattern is not None and (len(self.pattern) != self.total_layers or self.pattern.count("G") != self.global_layers or any(x not in {"L", "G"} for x in self.pattern)):
            raise ValueError("pattern must contain the configured number of L/G layers")
        return self


class TrainingParams(Params):
    tokens_trained: int | str | None = None


class RoadmapParams(Params):
    items: list[dict[str, str]] = Field(min_length=1)


class VisualBeat(Params):
    cue: Literal["establish", "explain"]
    at: float = Field(ge=0, lt=1)
    text: str = Field(min_length=1, max_length=64)
    phrase: str | None = Field(default=None, min_length=1, max_length=160)
    focus: float | None = Field(default=None, ge=0, le=1)
    sound: bool = False


class MathDiagram(Params):
    kind: Literal["flow", "fork", "tokens", "matrix", "stack", "grid", "groups", "rotation", "bars", "cache", "loss", "routes"]
    labels: list[str] = Field(min_length=2, max_length=6)
    values: list[float] | None = Field(default=None, min_length=2, max_length=6)
    details: list[str] | None = Field(default=None, max_length=3)

    @model_validator(mode="after")
    def validate_bar_values(self) -> MathDiagram:
        if self.kind == "routes" and (len(self.labels) != 5 or self.details is None or len(self.details) != 3):
            raise ValueError("routes require two shared labels, three route labels and one description per route")
        if self.kind == "bars":
            if self.values is None or len(self.values) != len(self.labels):
                raise ValueError("bar values must match diagram labels")
            if any(value < 0 or not math.isfinite(value) for value in self.values) or not any(self.values):
                raise ValueError("bar values must be finite, nonnegative and include at least one positive value")
        return self


class ExplainerParams(Params):
    cards: list[str] = Field(min_length=1, max_length=4)
    layout: Literal["sequence", "compare", "concept", "focus", "split", "hero"] = "sequence"
    visual_beats: list[VisualBeat] = Field(default_factory=list, max_length=8)
    illustration: Literal[
        "none", "spark", "orbit", "path", "network", "growth", "signal",
        "restaurant_request", "restaurant_response",
        "delivery_intro", "delivery_network", "delivery_menu", "delivery_receipt", "delivery_kitchen",
        "delivery_route", "delivery_tracking", "delivery_pickup", "delivery_handoff",
        "delivery_support", "delivery_settlement", "delivery_business",
        "recruiting_open", "recruiting_tasks", "recruiting_brief", "recruiting_evidence",
        "recruiting_profile", "recruiting_tokens", "recruiting_attention", "recruiting_context",
        "recruiting_training", "recruiting_scores", "recruiting_evaluation", "recruiting_review",
    ] = "none"
    character: bool = False
    upbeat: bool = False
    paced: bool = False
    photo: bool = False
    attention_pattern: list[Literal["local", "global"]] | None = Field(default=None, min_length=1, max_length=72)
    math_diagram: MathDiagram | None = None
    artwork_layout: Literal["cutaway"] | None = None

    @model_validator(mode="after")
    def ordered_visual_beats(self) -> ExplainerParams:
        cue_order = {"establish": 0, "explain": 1}
        positions = [(cue_order[beat.cue], beat.at) for beat in self.visual_beats]
        if sorted(set(positions)) != positions:
            raise ValueError("visual beats must be unique and ordered by cue and time")
        return self


class FootageParams(ExplainerParams):
    clips: tuple[int, int] = Field(description="Two ordered transcript clip IDs")


TEMPLATES: dict[str, tuple[type[BaseModel], tuple[str, ...]]] = {
    "TitleCard": (TitleParams, ("title_in", "hold")),
    "ModelScale": (ModelScaleParams, ("show_items", "highlight_ours")),
    "Tokenization": (TokenizationParams, ("show_text", "split_tokens", "show_ids", "to_vectors")),
    "TransformerStack": (TransformerParams, ("reveal_stack", "highlight_local", "highlight_global")),
    "TrainingLoop": (TrainingParams, ("predict", "measure_loss", "update_weights")),
    "Roadmap": (RoadmapParams, ("show_items", "emphasise_next")),
    "Explainer": (ExplainerParams, ("establish", "explain")),
    "FootageExplainer": (FootageParams, ("establish", "explain")),
}


def _lexicon(text: str, lexicon: Lexicon) -> str:
    result = text
    for word, pronunciation in lexicon.pronounce.items():
        result = re.sub(rf"(?<!\w){re.escape(word)}(?!\w)", lambda _: pronunciation, result, flags=re.I)
    return result


def _strings(value: Any) -> list[str]:
    """Collect text from nested template parameters for the privacy pre-check."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _strings(item)]
    if isinstance(value, list):
        return [text for item in value for text in _strings(item)]
    return []


def _resolve_params(value: Any, facts: dict[str, Fact], report, where: str, draft: bool) -> Any:
    if isinstance(value, str) and (match := PARAM_REF.fullmatch(value)):
        fact = facts.get(match.group(1))
        if fact is None:
            report("E_UNKNOWN_FACT", "error", where, "template parameter refers to an unknown fact")
            return value
        if fact.visibility == "internal":
            report("E_INTERNAL_FACT", "error", where, "internal facts cannot be rendered")
        elif fact.status == "draft":
            report("W_DRAFT_FACT" if draft else "E_DRAFT_FACT", "warning" if draft else "error", where, "fact is draft; output remains watermarked DRAFT")
        return fact.value
    if isinstance(value, dict):
        return {k: _resolve_params(v, facts, report, f"{where}.{k}", draft) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_params(v, facts, report, f"{where}[{i}]", draft) for i, v in enumerate(value)]
    return value


def compile_plan(project: Project, storyboard: Storyboard, factset: FactSet, lexicon: Lexicon, project_dir: Path, *, draft: bool = False) -> tuple[dict[str, Any], list[Issue]]:
    project_dir = project_dir.resolve()
    issues: list[Issue] = []
    def report(code: str, severity: str, where: str, message: str) -> None:
        issues.append(Issue(code=code, severity=severity, where=where, message=message))
    facts = factset.by_id()
    root = project_dir.parent.parent
    configured = project.privacy.get("denylist", Path("../../private/denylist.txt"))
    path = (project_dir / configured).resolve()
    privacy_root = root / "private"
    if not path.is_relative_to(privacy_root):
        raise ValueError("privacy denylist must stay within the project's private directory")
    deny_cache = load_denylist(root, path.relative_to(privacy_root).as_posix())
    resolved_scenes: list[dict[str, Any]] = []
    used_fact_ids: set[str] = set()
    draft_reasons: list[str] = []
    transcript = {}
    if project.explainer_footage:
        from sutramotion.services.footage import read_transcript

        transcript = read_transcript(project_dir / "media" / "transcript.json")
    for scene in storyboard.scenes:
        where = f"scenes[{scene.id}]"
        registered = TEMPLATES.get(scene.template)
        if registered is None:
            report("E_TEMPLATE", "error", where, f"unknown template '{scene.template}'")
            params = scene.params
            required_cues: tuple[str, ...] = ()
            labels: list[str] = []
        else:
            model, required_cues = registered
            params = _resolve_params(scene.params, facts, report, where + ".params", draft)
            try:
                params = model.model_validate(params).model_dump()
                if params.get("math_diagram") is None:
                    params.pop("math_diagram", None)
                if params.get("artwork_layout") is None:
                    params.pop("artwork_layout", None)
            except ValidationError as exc:
                report("E_PARAMS", "error", where, str(exc).replace("\n", " "))
            labels = [scene.title, *_strings(params)]
        cues = [segment.cue for segment in scene.segments]
        if registered is not None:
            for cue in cues:
                if cue not in required_cues:
                    report("E_CUE_UNKNOWN", "error", where, f"unknown template cue '{cue}'")
        for cue in required_cues:
            if cue not in cues: report("E_CUE_MISSING", "error", where, f"template cue '{cue}' is missing")
        if len(cues) != len(set(cues)):
            report("E_CUE_DUPLICATE", "error", where, "cue names must be unique within a scene")
        positions = [cues.index(cue) for cue in required_cues if cue in cues]
        if positions != sorted(positions): report("E_CUE_ORDER", "error", where, "template cues are out of narrative order")
        for label in labels:
            for hit in scan(label, root=project_dir.parent.parent, denylist=deny_cache, allow_percentages=project.explainer_script):
                report("E_PRIVACY", "error", where+".labels", f"possible {hit} detected; remove or redact the value")
        supplied_script = project.explainer_script and scene.template == "Explainer"
        recorded = scene.template == "FootageExplainer" and project.explainer_footage
        clips = [transcript.get(index) for index in params.get("clips", [])] if recorded else []
        exact = len(clips) == len(scene.segments) == 2 and all(
            clip is not None and clip.text == segment.text for clip, segment in zip(clips, scene.segments)
        )
        if scene.template == "FootageExplainer" and not exact:
            report("E_FOOTAGE", "error", where, "source narration must match the recorded transcript")
        out_segments: list[dict[str, Any]] = []
        for segment in scene.segments:
            seg_where = f"{where}.segments[{segment.id}]"
            display = segment.text
            spoken = segment.text
            used: list[str] = []
            for match in (() if supplied_script else PLACEHOLDER.finditer(segment.text)):
                fact_id = match.group(1); fact = facts.get(fact_id)
                if fact is None:
                    report("E_UNKNOWN_FACT", "error", seg_where, f"unknown fact '{fact_id}'")
                    continue
                used.append(fact_id); used_fact_ids.add(fact_id)
                if fact.visibility == "internal": report("E_INTERNAL_FACT", "error", seg_where, f"fact '{fact_id}' is internal and cannot be rendered")
                elif fact.status == "draft":
                    if draft:
                        report("W_DRAFT_FACT", "warning", seg_where, f"fact '{fact_id}' is draft; output will be DRAFT-watermarked")
                        draft_reasons.append(f"draft fact: {fact_id}")
                    else: report("E_DRAFT_FACT", "error", seg_where, f"fact '{fact_id}' is not approved")
                if segment.tense not in TENSE_FOR_KIND[fact.kind]:
                    report("E_TENSE", "error", seg_where, f"fact '{fact_id}' kind '{fact.kind}' is not allowed in tense '{segment.tense}'")
                display = display.replace(match.group(0), fact.display)
                spoken = spoken.replace(match.group(0), fact.spoken or fact.display)
            residual = PLACEHOLDER.sub("", segment.text)
            if not supplied_script and ("{{" in residual or "}}" in residual): report("E_PLACEHOLDER", "error", seg_where, "malformed fact placeholder")
            raw = PLACEHOLDER.sub(" ", segment.text)
            for token in lexicon.literal_tokens: raw = re.sub(re.escape(token), " ", raw, flags=re.I)
            if project.motion_style: raw = NAME_WITH_DIGITS.sub(" ", raw)  # explainers talk about named models
            if not (exact or supplied_script) and RAW_NUMBER.search(raw): report("E_RAW_NUMBER", "error", seg_where, "numbers must come from facts or configured literal_tokens")
            stripped = raw.lower()
            for allowed in NUMBER_WORD_ALLOW: stripped = re.sub(allowed, " ", stripped)
            number_words = [word for word in re.findall(r"[a-z]+", stripped) if word in NUMBER_WORDS]
            if not (exact or supplied_script) and number_words: report("E_NUMBER_WORD", "error", seg_where, "number words must come from fact references; reword without " + ", ".join(sorted(set(number_words))))
            if not (exact or supplied_script) and COMPARISON.search(segment.text):
                claim = facts.get(segment.claim_fact or "")
                if claim is None or claim.kind != "measured" or claim.status != "approved" or claim.visibility != "public":
                    report("E_COMPARISON", "error", seg_where, "comparison language needs an approved public measured claim_fact")
            spoken = _lexicon(spoken, lexicon)
            if not (exact or supplied_script) and re.search(r"\d", NAME_WITH_DIGITS.sub(" ", spoken) if project.motion_style else spoken): report("E_SPOKEN_DIGIT", "error", seg_where, "spoken text contains a digit after lexicon expansion")
            for surface in (segment.text, display):
                hits = scan(surface, root=project_dir.parent.parent, denylist=deny_cache,
                            allow_percentages=supplied_script)
                for hit in hits: report("E_PRIVACY", "error", seg_where, f"possible {hit} detected; remove or redact the value")
            out_segments.append({"id": segment.id, "cue": segment.cue, "tense": segment.tense, "display_text": display, "spoken_text": spoken, "facts_used": used, "gap_frames": segment.gap_frames if segment.gap_frames is not None else project.defaults.gap_frames})
        resolved_scenes.append({"id": scene.id, "title": scene.title, "template": scene.template, "params": params, "labels": labels, "avatar_mode": scene.avatar.mode, "avatar_expression": scene.avatar.expression, "head_frames": scene.head_frames if scene.head_frames is not None else project.defaults.head_frames, "tail_frames": scene.tail_frames if scene.tail_frames is not None else project.defaults.tail_frames, "segments": out_segments, "reel_only": scene.reel_only,
                                **({"source_clips": [clip.model_dump(mode="json") for clip in clips]} if exact else {})})
        if scene.title:
            for hit in scan(scene.title, root=project_dir.parent.parent, denylist=deny_cache, allow_percentages=project.explainer_script): report("E_PRIVACY", "error", where + ".title", f"possible {hit} detected; remove or redact the value")
        if scene.chapter:
            resolved_scenes[-1]["chapter"] = scene.chapter
            for hit in scan(scene.chapter, root=root, denylist=deny_cache, allow_percentages=project.explainer_script):
                report("E_PRIVACY", "error", where + ".chapter", f"possible {hit} detected; remove or redact the value")
    for fmt, thumbnail in storyboard.thumbnails.items():
        for hit in scan(thumbnail.title, root=project_dir.parent.parent, denylist=deny_cache, allow_percentages=project.explainer_script): report("E_PRIVACY", "error", f"thumbnails[{fmt}].title", f"possible {hit} detected; remove or redact the value")
    # Draft facts used only by visual parameters must still force draft output.
    if any(issue.code == "W_DRAFT_FACT" for issue in issues) and not draft_reasons:
        draft_reasons.append("draft fact used in template parameters")
    reasons: list[str] = []
    if not deny_cache:
        reasons.append("private denylist needs an owner review")
    if draft_reasons: reasons.extend(draft_reasons)
    if draft: reasons.append("explicit draft build requested")
    if project.explainer_footage: reasons.append("transcript-led footage edit")
    if project.explainer_script: reasons.append("user-supplied script draft")
    if project.providers.tts.name in {"kokoro", "espeak", "placeholder"}: reasons.append("placeholder/draft voice")
    spoken_provider = project.providers.tts.name
    if spoken_provider in {"recorded", "qwen3tts"}:
        from sutramotion.services.takes import accepted_take, all_takes

        if spoken_provider not in project.release.allowed_voices:
            reasons.append(f"{spoken_provider} is not release-allowed")
        accepted = all_takes(project_dir)
        for scene in resolved_scenes:
            for segment in scene["segments"]:
                take = accepted.get(f"{scene['id']}/{segment['id']}")
                if not accepted_take(project_dir, take, segment["spoken_text"], spoken_provider):
                    reasons.append(f"missing accepted current take: {scene['id']}/{segment['id']}")
    rig_path = project.avatar.get("rig")
    rig_file = (project_dir / rig_path / "rig.yaml") if rig_path else None
    if project.release.require_approved_rig:
        try:
            from ruamel.yaml import YAML
            rig_doc = YAML(typ="safe").load(rig_file.read_text(encoding="utf-8")) if rig_file and rig_file.is_file() else {}
        except Exception:
            rig_doc = {}
        if rig_doc.get("approved") is not True: reasons.append("missing or unapproved avatar rig")
    if project.providers.tts.name not in {"recorded"} and project.providers.tts.name not in {"qwen3tts"}: reasons.append("configured voice is draft-only")
    if reasons: build_class = "draft"
    else: build_class = "release"
    plan = {"project_id": project.id, "fact_snapshot": factset.snapshot_id, "build_class": build_class, "class_reasons": reasons, "formats": project.formats, "scenes": resolved_scenes, "order": {fmt: [s.id for s in storyboard.scenes_for(fmt)] for fmt in project.formats}, "hook_variants": storyboard.reel.hook_variants if storyboard.reel else [], "providers": project.providers.model_dump(), "issues": [i.model_dump() for i in issues if i.severity == "warning"]}
    plan["plan_hash"] = stable_hash(plan)
    return plan, issues
