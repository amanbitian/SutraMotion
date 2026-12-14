"""Data-only contracts for executable editorial skills."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, TypeAdapter, model_validator

from sutramotion.services.ai_editor.motion_components import Component
from sutramotion.services.ai_editor.timeline import ID, Clock, Strict

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{2,47}$")]
Version = Annotated[str, StringConstraints(pattern=r"^(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})$")]
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
Sample = Annotated[str, StringConstraints(pattern=r"^/web/assets/gallery/[a-zA-Z0-9_./-]+$")]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=360)]
Backend = Literal["ffmpeg", "hyperframes"]
Workflow = Literal["presenter", "cinematic", "education", "finance", "software", "podcast", "fpv", "3d", "anime"]
Tool = Literal["asset-inspection", "timeline-edits", "motion-components", "visual-highlights", "audio-onsets",
               "native-turntable", "frame-review", "transcript-review"]
Dependency = Literal["ffmpeg", "ffprobe", "hyperframes", "threejs", "programmable-motion", "visual-reviewer", "speech-model", "optical-stabilization"]


class SkillRef(Strict):
    id: Slug
    version: Version = "1.0.0"


class Tokens(Strict):
    background: Color
    accent: Color
    foreground: Color
    typography: Literal["sans", "serif", "mono"]
    caption_position: Literal["lower", "upper"] = "lower"
    motion: Literal["rise", "drift", "pop", "draw", "camera-push", "none"] = "rise"
    contrast: float = Field(default=1, ge=.75, le=1.25, strict=True)
    saturation: float = Field(default=1, ge=.3, le=1.6, strict=True)
    min_shot_ms: int = Field(default=700, ge=500, le=4000, strict=True)
    max_shot_ms: int = Field(default=4500, ge=1000, le=20_000, strict=True)
    music_gain: float = Field(default=.18, ge=0, le=.35, strict=True)

    @model_validator(mode="after")
    def timing(self):
        if self.max_shot_ms < self.min_shot_ms:
            raise ValueError("Maximum shot duration must meet the minimum")
        return self


class Provenance(Strict):
    repository: Literal["sutramotion", "motion-skills", "final-phase-lite", "claude-shorts", "ghost-editor", "threejs-skills"]
    commit: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")] | None = None
    license: Literal["MIT", "project-owned", "user-authorized"]
    usage: Note


class Skill(Strict):
    schema_version: Literal[1] = 1
    ref: SkillRef
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=72)]
    description: Note
    category: Workflow
    workflows: list[Workflow] = Field(min_length=1, max_length=5)
    thumbnail: Sample
    motion_preview: Sample | None = None
    preview_label: Note
    status: Literal["implemented", "partial", "experimental"]
    complexity: Literal["low", "medium", "high"]
    renderers: list[Backend] = Field(min_length=1, max_length=2)
    native_adapters: list[Literal["threejs", "programmable-motion", "anime", "cinematic"]] = Field(default_factory=list, max_length=4)
    required_tools: list[Tool] = Field(min_length=1, max_length=8)
    optional_tools: list[Tool] = Field(default_factory=list, max_length=8)
    dependencies: list[Dependency] = Field(min_length=1, max_length=8)
    optional_dependencies: list[Dependency] = Field(default_factory=list, max_length=8)
    media_types: list[Literal["video", "image", "audio", "script"]] = Field(min_length=1, max_length=4)
    model_capabilities: list[Literal["structured-json", "vision-json"]] = Field(default_factory=list, max_length=2)
    instructions: list[Note] = Field(min_length=1, max_length=6)
    tokens: Tokens
    templates: list[Slug] = Field(max_length=12)
    transition_rules: Note
    typography_rules: Note
    caption_rules: Note
    audio_rules: Note
    pacing_rules: Note
    rubric: list[Note] = Field(min_length=2, max_length=8)
    limitations: list[Note] = Field(min_length=1, max_length=6)
    provenance: list[Provenance] = Field(min_length=1, max_length=5)
    example_projects: list[Slug] = Field(min_length=1, max_length=6)
    regression_tests: list[Note] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def reviewed_contract(self):
        from sutramotion.services.ai_editor.motion_components import CATALOG

        for uri in filter(None, (self.thumbnail, self.motion_preview)):
            if ".." in uri:
                raise ValueError("Skill previews must use reviewed local gallery assets")
        if set(self.templates) - CATALOG.keys():
            raise ValueError("Skill references a template outside the reviewed component registry")
        if self.category not in self.workflows or set(self.required_tools) & set(self.optional_tools):
            raise ValueError("Invalid workflow or overlapping tool declarations")
        if "hyperframes" in self.dependencies and self.renderers != ["hyperframes"]:
            raise ValueError("Required HyperFrames needs a HyperFrames-only contract")
        return self


class Cut(Strict):
    asset_id: ID
    in_ms: Clock
    out_ms: Clock

    @model_validator(mode="after")
    def duration(self):
        if not 200 <= self.out_ms - self.in_ms <= 30_000:
            raise ValueError("Manual cuts must run from 200 ms to 30 seconds")
        return self


class Run(Strict):
    expected_revision: int = Field(ge=0, strict=True)
    ref: SkillRef | None = None
    workflow: Workflow | None = None
    renderer: Backend | None = None
    mode: Literal["manual", "assisted", "autonomous"] = "assisted"
    brief: str = Field(default="", max_length=1400)
    script: str = Field(default="", max_length=1600)
    title: str = Field(default="", max_length=100)
    asset_ids: list[ID] = Field(default_factory=list, max_length=8)
    music_id: ID | None = None
    channel: ID | None = None
    target_ms: int = Field(default=6000, ge=1200, le=45_000, strict=True)
    components: list[Component] = Field(default_factory=list, max_length=4)
    manual_cuts: list[Cut] = Field(default_factory=list, max_length=12)
    verify_output: bool = False
    use_model: bool = False
    use_critic: bool = False
    correction_limit: int = Field(default=1, ge=0, le=2, strict=True)
    native_turntable: bool = False
    stabilize_video: bool = False
    transcript_job: ID | None = None
    specification_job: ID | None = None
    specification_override: Skill | None = None

    @model_validator(mode="after")
    def mode_contract(self):
        if self.mode == "manual" and (self.use_model or self.use_critic):
            raise ValueError("Manual skill runs use the approved cut list and local rules")
        if (self.mode == "autonomous" or self.use_critic) and not self.verify_output:
            raise ValueError("Autonomous application and visual review require rendered technical verification")
        if self.mode != "manual" and self.manual_cuts:
            raise ValueError("Choose manual mode to use an exact source cut list")
        if self.specification_job and (self.mode == "autonomous" or self.ref is not None):
            raise ValueError("Reference specification previews require explicit review and a single source specification")
        if self.specification_override and not self.specification_job:
            raise ValueError("Provide an authorized builder job for an edited specification preview")
        if self.stabilize_video and (self.manual_cuts or self.native_turntable):
            raise ValueError("Stabilization uses an explicitly selected video source and assisted shot planning")
        if len(set(self.asset_ids)) != len(self.asset_ids):
            raise ValueError("Choose each source only once")
        return self


class Preference(Strict):
    scope: Literal["one-off", "project", "channel", "skill", "global"]
    disposition: Literal["accepted", "rejected", "preference"] = "preference"
    text: Note
    project_id: ID | None = None
    channel: ID | None = None
    skill: SkillRef | None = None
    supporting_revision: int | None = Field(default=None, ge=0, strict=True)
    effect: Literal["shorter-shots", "longer-shots", "restrained-motion", "quiet-music"] | None = None

    @model_validator(mode="after")
    def scope_contract(self):
        if any((key is not None) != required for key, required in (
            (self.channel, self.scope == "channel"), (self.skill, self.scope == "skill"),
        )):
            raise ValueError("Set a matching channel or skill only for that preference scope")
        if self.scope in {"project", "one-off"} and self.project_id is None:
            raise ValueError("This preference requires a project")
        if self.supporting_revision is not None and self.project_id is None:
            raise ValueError("A supporting revision requires its project")
        if self.scope == "one-off" and self.effect is not None:
            raise ValueError("One-off feedback cannot set a reusable effect")
        return self


class Builder(Strict):
    expected_revision: int = Field(ge=0, strict=True)
    ref: SkillRef
    authorized: Literal[True]
    asset_id: ID | None = None


@lru_cache(maxsize=1)
def builtins() -> dict[tuple[str, str], Skill]:
    items = TypeAdapter(list[Skill]).validate_json(Path(__file__).with_name("editing-skills.json").read_bytes())
    result = {(item.ref.id, item.ref.version): item for item in items}
    if len(result) != len(items):
        raise ValueError("Bundled skill versions must be unique")
    return result
