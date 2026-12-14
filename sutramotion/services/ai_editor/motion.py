"""Versioned motion contracts for the canonical editor revision."""
from __future__ import annotations

from itertools import pairwise
from typing import Annotated, Literal

from pydantic import Field, StrictFloat, StringConstraints, model_validator

from sutramotion.services.ai_editor.timeline import ID, Clock, Strict

Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
Unit = Annotated[float, Field(strict=True, ge=0, le=1)]
Ease = Literal["linear", "hold", "ease-in", "ease-out", "ease-in-out", "bezier", "spring"]
Property = Literal["x", "y", "scale", "rotation", "opacity", "color", "anchor_x", "anchor_y", "crop",
                   "mask", "gain", "progress"]
CAMERA = "__camera"
BACKGROUND = "__background"
PROPERTIES = {
    "x": (-2, 2), "y": (-2, 2), "scale": (.05, 4), "rotation": (-1440, 1440),
    "opacity": (0, 1), "anchor_x": (0, 1), "anchor_y": (0, 1), "mask": (0, 1),
    "gain": (0, 4), "progress": (0, 1),
}
PRESETS = {
    "rise": {"y": (.18, 0, "ease-out"), "opacity": (0, 1, "ease-out")},
    "drift": {"x": (-.08, .08, "ease-in-out")},
    "pop": {"scale": (.72, 1, "spring"), "opacity": (0, 1, "ease-out")},
    "draw": {"progress": (0, 1, "ease-in-out")},
    "camera-push": {"scale": (1, 1.2, "ease-in-out"), "x": (0, -.04, "ease-in-out")},
}
TRANSITIONS = ("cut", "dissolve", "fade", "slide", "wipe", "zoom", "blur", "push", "mask-reveal", "geometric")


def prune_deleted(data, retained: set[str]):
    """Remove dependents of a layer removed by an editor operation."""
    if not data:
        return
    targets = retained | {CAMERA, BACKGROUND}
    data["tracks"] = [item for item in data["tracks"] if item["target"] in targets]
    for name in ("effects", "intermediates"):
        data[name] = {key: value for key, value in data.get(name, {}).items() if key in retained}
    data["cues"] = [item for item in data["cues"] if not item.get("clip_id") or item["clip_id"] in retained]
    cues = {item["id"] for item in data["cues"]}
    data["transitions"] = [item for item in data["transitions"] if item["outgoing"] in retained and
                           item["incoming"] in retained and (not item.get("cue_id") or item["cue_id"] in cues)]
    data["ducks"] = [item for item in data["ducks"] if item["target"] in retained]


class Keyframe(Strict):
    time_ms: Clock
    value: StrictFloat | Color | tuple[Unit, Unit, Unit, Unit]
    ease: Ease = "linear"
    bezier: tuple[Unit, Unit, Unit, Unit] | None = None

    @model_validator(mode="after")
    def curve(self):
        if (self.ease == "bezier") != (self.bezier is not None):
            raise ValueError("Cubic Bézier requires four normalized control values")
        return self


class KeyframeTrack(Strict):
    target: ID
    property: Property
    keys: list[Keyframe] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def sequence(self):
        if any(a.time_ms >= b.time_ms for a, b in pairwise(self.keys)):
            raise ValueError("Keyframe times must be unique and increasing")
        for key in self.keys:
            if self.property == "color":
                valid = isinstance(key.value, str)
            elif self.property == "crop":
                valid = isinstance(key.value, tuple) and max(key.value[0] + key.value[2], key.value[1] + key.value[3]) <= .95
            else:
                low, high = PROPERTIES[self.property]
                valid = isinstance(key.value, float) and low <= key.value <= high
            if not valid:
                raise ValueError(f"Invalid keyframe value for {self.property}")
            if self.property == "gain" and key.ease not in {"hold", "linear"}:
                raise ValueError("Gain keyframes support linear and hold interpolation")
        return self


class Effect(Strict):
    mask: Literal["none", "ellipse", "rounded", "diamond"] = "none"
    radius: Unit = .08
    blend: Literal["normal", "multiply", "screen", "overlay", "soft-light"] = "normal"
    shadow: bool = False
    brightness: Annotated[float, Field(strict=True, ge=.5, le=1.5)] = 1
    saturation: Annotated[float, Field(strict=True, ge=0, le=2)] = 1
    parallax: Annotated[float, Field(strict=True, ge=-1, le=1)] = 0
    motion_blur: Unit = 0


class Transition(Strict):
    id: ID
    kind: Literal["cut", "dissolve", "fade", "slide", "wipe", "zoom", "blur", "push", "mask-reveal", "geometric"]
    outgoing: ID
    incoming: ID
    start_ms: Clock
    duration_ms: int = Field(ge=0, le=5000, strict=True)
    direction: Literal["left", "right", "up", "down"] = "left"
    cue_id: ID | None = None

    @model_validator(mode="after")
    def timing(self):
        if self.outgoing == self.incoming or (self.kind == "cut") != (self.duration_ms == 0):
            raise ValueError("A cut requires two different clips and zero overlap. Other transitions require positive overlap.")
        return self


class CueEvent(Strict):
    id: ID
    kind: Literal["word", "narration", "beat", "event"]
    label: str = Field(min_length=1, max_length=80)
    time_ms: Clock
    provenance: Literal["approved", "measured", "estimated"] = "approved"
    job_id: ID | None = None
    asset_id: ID | None = None
    clip_id: ID | None = None
    source_ms: Clock | None = None

    @model_validator(mode="after")
    def provenance_fields(self):
        if self.provenance == "measured":
            if self.kind not in {"beat", "word"} or None in (self.job_id, self.asset_id, self.clip_id, self.source_ms):
                raise ValueError("Measured cues must include a beat or word result and its source mapping")
        elif any(value is not None for value in (self.job_id, self.asset_id, self.clip_id, self.source_ms)):
            raise ValueError("Source evidence is reserved for measured cues")
        return self


class Duck(Strict):
    target: ID
    start_ms: Clock
    end_ms: Clock
    gain: Unit = .35
    ramp_ms: int = Field(default=120, ge=0, le=1000, strict=True)

    @model_validator(mode="after")
    def duration(self):
        if self.start_ms >= self.end_ms or self.ramp_ms * 2 > self.end_ms - self.start_ms:
            raise ValueError("The ducking ramps must fit inside the ducking range")
        return self


class Intermediate(Strict):
    renderer: Literal["threejs", "programmable", "ffmpeg", "hyperframes"]
    sha256: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class Motion(Strict):
    version: Literal[1] = 1
    tracks: list[KeyframeTrack] = Field(default_factory=list, max_length=80)
    effects: dict[ID, Effect] = Field(default_factory=dict, max_length=32)
    transitions: list[Transition] = Field(default_factory=list, max_length=16)
    cues: list[CueEvent] = Field(default_factory=list, max_length=128)
    ducks: list[Duck] = Field(default_factory=list, max_length=24)
    intermediates: dict[ID, Intermediate] = Field(default_factory=dict, max_length=32)

    @model_validator(mode="after")
    def budget(self):
        if len({(item.target, item.property) for item in self.tracks}) != len(self.tracks):
            raise ValueError("Only one keyframe track per object property is allowed")
        if sum(len(item.keys) for item in self.tracks) > 1024:
            raise ValueError("The revision supports up to 1,024 motion keys")
        for items in (self.transitions, self.cues):
            if len({item.id for item in items}) != len(items):
                raise ValueError("Motion identifiers must be unique")
        return self

    def validate_revision(self, timeline, overlays):
        pictures = {clip.id: (track, clip) for track in timeline.tracks if track.kind == "video" for clip in track.clips}
        audio = {clip.id: clip for track in timeline.tracks for clip in track.clips}
        visual = {key: (clip.start_ms, clip.end_ms, "picture") for key, (_, clip) in pictures.items()}
        visual.update({cue.id: (cue.start_ms, cue.end_ms, "caption") for track in timeline.tracks for cue in track.cues})
        for layer in overlays:
            visual[layer.id] = (layer.start_ms, layer.end_ms, layer.kind)
            for child in getattr(layer, "children", []):
                visual[child.id] = (layer.start_ms + child.start_ms, layer.start_ms + child.end_ms, child.kind)
        duration = timeline.duration_ms
        if {CAMERA, BACKGROUND} & (visual.keys() | audio.keys()):
            raise ValueError("The animation camera and background use reserved object identifiers")
        if len(self.effects.keys() - visual.keys()):
            raise ValueError("Effects require an existing visual layer")
        if self.intermediates.keys() - pictures.keys():
            raise ValueError("An editable intermediate reference requires an imported picture clip")
        for track in self.tracks:
            if track.target in {CAMERA, BACKGROUND}:
                allowed = {"x", "y", "scale", "rotation"} if track.target == CAMERA else {"color"}
                if track.property not in allowed:
                    raise ValueError("That property is unsupported on the camera or background")
                start, end = 0, duration
            elif track.property == "gain" and track.target in audio:
                clip = audio[track.target]
                start, end = clip.start_ms, clip.end_ms
            elif track.target in visual and track.property != "gain":
                start, end, kind = visual[track.target]
                if (track.property == "color" and kind not in {"text", "shape", "caption", "svg", "component"} or
                        track.property == "progress" and kind != "component"):
                    raise ValueError("That property is unsupported on the selected layer")
                if track.property in {"crop", "mask"} and track.target in pictures and pictures[track.target][1].crop:
                    raise ValueError("Animated clipping requires clearing the clip's static source crop")
                if (track.property == "crop" and any(item.target == track.target and item.property == "mask" for item in self.tracks)
                        or track.property == "crop" and self.effects.get(track.target, Effect()).mask != "none"):
                    raise ValueError("Animated crop cannot be combined with a mask on the same layer")
            else:
                raise ValueError("Keyframes require a supported property and existing layer")
            if track.keys[0].time_ms < start or track.keys[-1].time_ms > end:
                raise ValueError("Motion keys must fit inside the layer's timeline range")
        active = {track.id for track in timeline.active_tracks()}
        participating = set()
        cues = {cue.id: cue for cue in self.cues}
        for transition in self.transitions:
            outgoing, incoming = (pictures.get(transition.outgoing), pictures.get(transition.incoming))
            if not outgoing or not incoming or any(item[0].id not in active for item in (outgoing, incoming)):
                raise ValueError("Transitions require two active picture clips")
            a, b = outgoing[1], incoming[1]
            end = transition.start_ms + transition.duration_ms
            if transition.kind == "cut":
                valid = a.end_ms == b.start_ms == transition.start_ms
            else:
                valid = a.start_ms < b.start_ms == transition.start_ms < a.end_ms == end <= b.end_ms
            if not valid:
                raise ValueError("Transition timing must match the cut or the entire overlap between its clips")
            if transition.cue_id:
                beat = cues.get(transition.cue_id)
                if not beat or beat.kind != "beat" or beat.provenance == "estimated" or beat.time_ms != transition.start_ms:
                    raise ValueError("A beat-anchored transition must start on its measured or approved beat")
            if transition.kind in {"wipe", "mask-reveal", "geometric"} and (
                b.crop or self.effects.get(b.id, Effect()).mask != "none" or
                any(track.target == b.id and track.property in {"mask", "crop"} for track in self.tracks)
            ):
                raise ValueError("A reveal transition cannot replace the incoming clip's existing crop or mask")
            for key in (a.id, b.id):
                if key in participating:
                    raise ValueError("A clip can participate in only one transition")
                participating.add(key)
        for cue in self.cues:
            if cue.time_ms > duration:
                raise ValueError("Animation cue must fit the timeline")
            if cue.provenance == "measured":
                clip = audio.get(cue.clip_id)
                if (not clip or clip.asset_id != cue.asset_id or not clip.source_in_ms <= cue.source_ms < clip.source_out_ms
                        or cue.time_ms != clip.start_ms + round((cue.source_ms - clip.source_in_ms) / clip.speed)):
                    raise ValueError("Measured cue must match the saved source trim and speed")
        for item in self.ducks:
            clip = audio.get(item.target)
            if not clip or not clip.start_ms <= item.start_ms < item.end_ms <= clip.end_ms:
                raise ValueError("Ducking must fit an existing media clip")
        for target in {item.target for item in self.ducks}:
            windows = sorted((d for d in self.ducks if d.target == target), key=lambda item: item.start_ms)
            if any(a.end_ms > b.start_ms for a, b in pairwise(windows)):
                raise ValueError("Ducking ranges on the same clip cannot overlap")


def audio_volume(motion: Motion | None, target: str, origin: int, gain: float) -> str:
    """FFmpeg and the Web Audio monitor share linear and hold envelope semantics."""
    if motion is None:
        return f"volume={gain:.9f}"
    keys = next((track.keys for track in motion.tracks if track.target == target and track.property == "gain"), None)
    windows = [item for item in motion.ducks if item.target == target]
    if not keys and not windows:
        return f"volume={gain:.9f}"
    time = f"(t*1000+{origin})"
    expression = "1"
    if keys:
        expression = f"{keys[-1].value:.9g}"
        for first, last in reversed(list(pairwise(keys))):
            value = f"{first.value:.9g}"
            if first.ease != "hold":
                value = f"({value}+({last.value-first.value:.9g})*({time}-{first.time_ms})/{last.time_ms-first.time_ms})"
            expression = f"if(lt({time},{last.time_ms}),{value},{expression})"
        expression = f"if(lt({time},{keys[0].time_ms}),{keys[0].value:.9g},{expression})"
    for duck in windows:
        ramp = (f"clip(min({time}-{duck.start_ms},{duck.end_ms}-{time})/{duck.ramp_ms},0,1)" if duck.ramp_ms
                else f"gte({time},{duck.start_ms})*lt({time},{duck.end_ms})")
        expression += f"*(1-{1-duck.gain:.9g}*({ramp}))"
    return f"volume='{gain:.9g}*({expression})':eval=frame"
