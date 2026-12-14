"""Canonical editor revision and its deterministic time mapping."""
from __future__ import annotations

from fractions import Fraction
from itertools import pairwise
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_serializer,
    model_validator,
)

from sutramotion.services.ai_editor.hud_cleanup import HudCleanup, supports_hud_cleanup

MAX_TIME_MS = 4 * 60 * 60 * 1000
ID = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
Clock = Annotated[int, Field(strict=True, ge=0, le=MAX_TIME_MS)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Profile(Strict):
    width: int = Field(default=1920, strict=True, ge=160, le=3840, multiple_of=2)
    height: int = Field(default=1080, strict=True, ge=160, le=3840, multiple_of=2)
    fps: Literal[24, 25, 30, 50, 60] = 30

    @model_validator(mode="after")
    def pixel_budget(self):
        if self.width * self.height > 3840 * 2160:
            raise ValueError("Output exceeds the 4K pixel budget")
        return self


class Crop(Strict):
    x: float = Field(ge=0, lt=1)
    y: float = Field(ge=0, lt=1)
    width: float = Field(ge=.05, le=1)
    height: float = Field(ge=.05, le=1)

    @model_validator(mode="after")
    def bounds(self):
        if self.x + self.width > 1.000000001 or self.y + self.height > 1.000000001:
            raise ValueError("Crop must fit within the source frame")
        return self


class ColorGrade(Strict):
    brightness: float = Field(default=0, strict=True, ge=-.25, le=.25)
    contrast: float = Field(default=1, strict=True, ge=.5, le=1.5)
    saturation: float = Field(default=1, strict=True, ge=0, le=2)


class Clip(Strict):
    id: ID
    asset_id: ID
    start_ms: Clock
    source_in_ms: Clock = 0
    source_out_ms: Clock
    speed: float = Field(default=1, ge=.25, le=4)
    gain: float = Field(default=1, ge=0, le=4)
    fit: Literal["contain", "cover"] = "contain"
    opacity: float = Field(default=1, ge=0, le=1)
    fade_in_ms: Clock = 0
    fade_out_ms: Clock = 0
    crop: Crop | None = None
    grade: ColorGrade | None = None
    audio_stream: int = Field(default=0, strict=True, ge=0, le=15)
    hud_cleanup: HudCleanup | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        document = handler(self)
        if self.hud_cleanup is None:
            document.pop("hud_cleanup", None)
        return document

    @property
    def duration_ms(self) -> int:
        return round(Fraction(self.source_out_ms - self.source_in_ms) / Fraction(str(self.speed)))

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.duration_ms

    @model_validator(mode="after")
    def bounds(self):
        if self.source_out_ms <= self.source_in_ms or self.duration_ms < 1 or self.end_ms > MAX_TIME_MS:
            raise ValueError("Clip must have a positive duration and stay within the timeline limit")
        if self.fade_in_ms + self.fade_out_ms > self.duration_ms:
            raise ValueError("Clip fades must fit inside its output duration")
        if self.grade and self.grade == ColorGrade():
            self.grade = None
        return self


class Cue(Strict):
    id: ID
    start_ms: Clock
    end_ms: Clock
    text: str = Field(min_length=1, max_length=240)

    @model_validator(mode="after")
    def bounds(self):
        if self.start_ms >= self.end_ms or not self.text.strip():
            raise ValueError("Caption must have text and a positive duration")
        return self


class Marker(Strict):
    id: ID
    time_ms: Clock
    label: str = Field(min_length=1, max_length=100)


class Track(Strict):
    id: ID
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["video", "audio", "caption"]
    muted: bool = False
    solo: bool = False
    locked: bool = False
    clips: list[Clip] = Field(default_factory=list, max_length=96)
    cues: list[Cue] = Field(default_factory=list, max_length=300)

    @model_validator(mode="after")
    def composition(self):
        if (self.clips and self.kind == "caption") or (self.cues and self.kind != "caption"):
            raise ValueError("Caption tracks accept cues and media tracks accept clips")
        if self.kind != "video" and any(clip.grade for clip in self.clips):
            raise ValueError("Color adjustments require a video track")
        if self.kind != "video" and any(clip.hud_cleanup for clip in self.clips):
            raise ValueError("FPV HUD cleanup requires a video track")
        for spans in (self.clips, self.cues):
            spans.sort(key=lambda item: (item.start_ms, item.id))
            if any(first.end_ms > second.start_ms for first, second in pairwise(spans)):
                raise ValueError("Items on the same track cannot overlap")
        return self


class Timeline(Strict):
    schema_version: Literal[1] = 1
    profile: Profile = Field(default_factory=Profile)
    tracks: list[Track] = Field(default_factory=lambda: [
        Track(id="video", name="Video", kind="video"),
        Track(id="audio", name="Audio", kind="audio"),
        Track(id="captions", name="Captions", kind="caption"),
    ], max_length=16)
    markers: list[Marker] = Field(default_factory=list, max_length=200)
    composition: dict | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        document = handler(self)
        if self.composition is None:
            document.pop("composition", None)
        return document

    @property
    def duration_ms(self) -> int:
        return max((clip.end_ms for track in self.tracks for clip in track.clips), default=0)

    def active_tracks(self) -> list[Track]:
        solo_kinds = {track.kind for track in self.tracks if track.solo and not track.muted}
        return [track for track in self.tracks if not track.muted and (track.kind not in solo_kinds or track.solo)]

    @model_validator(mode="after")
    def validate_timeline(self):
        clips = [clip for track in self.tracks for clip in track.clips]
        cues = [cue for track in self.tracks for cue in track.cues]
        identifiers = [item.id for item in [*self.tracks, *self.markers, *clips, *cues]]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("Timeline item IDs must be unique")
        if len(clips) > 96 or len(cues) > 300:
            raise ValueError("Timeline supports up to 96 clips and 300 caption cues")
        if any(cue.end_ms > self.duration_ms for cue in cues):
            raise ValueError("Caption must end within the edited media duration")
        active = sorted((cue for track in self.active_tracks() for cue in track.cues), key=lambda cue: cue.start_ms)
        if any(left.end_ms > right.start_ms for left, right in pairwise(active)):
            raise ValueError("Active caption tracks cannot show overlapping cues")
        self.markers.sort(key=lambda marker: (marker.time_ms, marker.id))
        if self.composition is not None:
            from sutramotion.services.ai_editor.hyperframes.composition import Extension

            extension = Extension.model_validate(self.composition)
            extension.validate_revision(self)
            self.composition = extension.model_dump(mode="json")
        return self

    def check_assets(self, assets: dict[str, dict]) -> None:
        if self.composition:
            for layer in self.composition["overlays"]:
                for item in layer.get("children", [layer]):
                    if item["kind"] == "image" and assets.get(item["asset_id"], {}).get("kind") != "image":
                        raise ValueError("Composition images must be imported into this project")
        motion = (self.composition or {}).get("motion") or {}
        gains = {track["target"] for track in motion.get("tracks", []) if track["property"] == "gain"}
        gains.update(item["target"] for item in motion.get("ducks", []))
        for track in self.tracks:
            for clip in track.clips:
                asset = assets.get(clip.asset_id)
                if asset is None:
                    raise ValueError(f"Unknown asset on clip {clip.id}")
                if clip.id in gains and not asset["has_audio"]:
                    raise ValueError("Gain and ducking require a source with audio")
                intermediate = motion.get("intermediates", {}).get(clip.id)
                if intermediate and (asset["kind"] != "video" or asset["sha256"] != intermediate["sha256"]):
                    raise ValueError("Intermediate metadata must match the hash of the imported video")
                kind = asset["kind"]
                if track.kind == "video" and kind not in {"video", "image"}:
                    raise ValueError("Video tracks require video or image assets")
                if track.kind == "audio" and not asset["has_audio"]:
                    raise ValueError("Audio tracks require an asset with audio")
                if clip.hud_cleanup and (kind != "video" or asset.get("rotation")
                                         or not supports_hud_cleanup(asset["width"], asset["height"])):
                    raise ValueError("FPV HUD cleanup requires an upright 16:9 video of at least 320×180")
                if kind == "image":
                    if clip.source_out_ms > 60 * 60 * 1000:
                        raise ValueError("Still image clip exceeds one hour")
                elif clip.source_out_ms > asset["duration_ms"]:
                    raise ValueError(f"Clip {clip.id} extends past its source")
                if clip.audio_stream >= max(1, asset["audio_streams"]):
                    raise ValueError(f"Clip {clip.id} selects an unavailable audio stream")
                if clip.end_ms * self.profile.fps // 1000 == clip.start_ms * self.profile.fps // 1000 and track.kind == "video":
                    raise ValueError(f"Clip {clip.id} is shorter than one output frame")
