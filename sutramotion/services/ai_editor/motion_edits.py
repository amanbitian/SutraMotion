"""Typed animation edits shared by the motion inspector and director."""
from __future__ import annotations

from typing import Literal

from pydantic import Field, TypeAdapter, model_validator

from sutramotion.services.ai_editor.motion import (
    BACKGROUND,
    CAMERA,
    PRESETS,
    CueEvent,
    Duck,
    Effect,
    Intermediate,
    Keyframe,
    KeyframeTrack,
    Motion,
    Property,
    Transition,
)
from sutramotion.services.ai_editor.motion_components import Component
from sutramotion.services.ai_editor.timeline import ID, Clock, Strict


class KeyChange(Strict):
    property: Property
    time_ms: Clock
    key: Keyframe | None = None


class Preset(Strict):
    name: Literal["rise", "drift", "pop", "draw", "camera-push"]
    start_ms: Clock
    end_ms: Clock


class Placement(Strict):
    id: ID
    start_ms: Clock
    end_ms: Clock
    component: Component


class TransitionChange(Strict):
    id: ID
    duration_ms: int = Field(ge=0, le=5000, strict=True)


class Synchronize(Strict):
    cue_id: ID
    property: Property
    key: Keyframe


class MotionValues(Strict):
    tracks: list[KeyframeTrack] = Field(max_length=4)


MOTION_OPS = {
    "add_keyframe": KeyChange, "update_keyframe": KeyChange, "remove_keyframe": KeyChange,
    "set_interpolation": KeyChange, "apply_animation_preset": Preset,
    "create_motion_component": Placement, "set_component_properties": Component, "add_transition": Transition,
    "set_transition_duration": TransitionChange, "remove_transition": ID, "set_animation_cue": CueEvent,
    "synchronize_to_word": Synchronize, "synchronize_to_beat": Synchronize, "synchronize_to_event": Synchronize,
    "set_camera_keyframes": MotionValues, "set_motion_effect": Effect, "set_ducking": Duck,
    "remove_ducking": Clock, "replace_motion_track": KeyframeTrack, "register_intermediate": Intermediate,
}
TYPES = {key: TypeAdapter(value) for key, value in MOTION_OPS.items()}
GLOBAL = {"create_motion_component", "add_transition", "set_transition_duration", "remove_transition",
          "set_animation_cue", "set_camera_keyframes"}


class MotionEdit(Strict):
    op: Literal["add_keyframe", "update_keyframe", "remove_keyframe", "set_interpolation",
                "apply_animation_preset", "create_motion_component", "set_component_properties",
                "add_transition", "set_transition_duration", "remove_transition", "set_animation_cue",
                "synchronize_to_word", "synchronize_to_beat", "synchronize_to_event", "set_camera_keyframes",
                "set_motion_effect", "set_ducking", "remove_ducking", "replace_motion_track", "register_intermediate"]
    id: ID | None = None
    value: KeyChange | Preset | Placement | Component | Transition | TransitionChange | CueEvent | Synchronize | MotionValues | KeyframeTrack | Effect | Duck | Intermediate | ID | Clock

    @model_validator(mode="after")
    def shape(self):
        if (self.op in GLOBAL) != (self.id is None):
            raise ValueError("Supply an object ID only for an operation targeting an existing object")
        self.value = TYPES[self.op].validate_python(self.value)
        if isinstance(self.value, KeyChange) and (self.op == "remove_keyframe") != (self.value.key is None):
            raise ValueError("Provide keyframe data when adding or updating a key")
        return self


def layer_motion(motion, key):
    if not motion:
        return (), None, (), (), None
    return ([track for track in motion.tracks if track.target == key], motion.effects.get(key),
            [transition for transition in motion.transitions if key in (transition.outgoing, transition.incoming)],
            [duck for duck in motion.ducks if duck.target == key], motion.intermediates.get(key))


def apply_motion_edit(extension, timeline, edit, objects, scope, editable, scoped, add, *, approved=None):
    from sutramotion.services.ai_editor.hyperframes.composition import Graphic

    state = extension.motion or Motion()
    extension.motion = state
    op, target, value = edit.op, edit.id, edit.value
    if op in GLOBAL or target in {CAMERA, BACKGROUND}:
        if scope.kind != "project":
            raise ValueError("Global motion, transitions and cue changes require project scope")
    elif target not in objects:
        track = next((track for track in timeline.tracks if track.kind == "audio" and
                      any(clip.id == target for clip in track.clips)), None)
        if not track or track.locked or (scope.kind == "selection" and target not in scope.ids):
            raise ValueError("Select an unlocked object or audio layer within scope")
        clip = next(clip for clip in track.clips if clip.id == target)
        scoped(clip.start_ms, clip.end_ms)
    else:
        editable(target, objects)

    def replace_track(key, property_name, keys):
        ident = (key, property_name)
        state.tracks = [item for item in state.tracks if (item.target, item.property) != ident]
        if keys:
            state.tracks.append(KeyframeTrack(target=key, property=property_name, keys=sorted(keys, key=lambda item: item.time_ms)))

    def change(key, property_name, at, frame, mode):
        keys = next((item.keys for item in state.tracks if item.target == key and item.property == property_name), [])
        existing = next((item for item in keys if item.time_ms == at), None)
        if mode == "add_keyframe" and existing is not None:
            raise ValueError("A keyframe already exists at that time")
        if mode != "add_keyframe" and existing is None:
            raise ValueError("No keyframe exists at that time")
        remaining = [item for item in keys if item.time_ms != at]
        if frame is not None:
            if mode == "set_interpolation":
                frame = existing.model_copy(update={"ease": frame.ease, "bezier": frame.bezier})
            if any(item.time_ms == frame.time_ms for item in remaining):
                raise ValueError("A keyframe already exists at the new time")
            remaining.append(frame)
        replace_track(key, property_name, remaining)

    def component_allowed(component, old=None):
        if (approved is not None and component != old and component not in approved and
                (not old or component.model_dump(exclude={"color"}) != old.model_dump(exclude={"color"}))):
            raise ValueError("Use the exact component inputs approved by the user")

    if isinstance(value, KeyChange):
        change(target, value.property, value.time_ms, value.key, op)
    elif op == "register_intermediate":
        if approved is not None:
            raise ValueError("Only a user may declare the renderer that produced an intermediate")
        state.intermediates[target] = value
    elif op == "replace_motion_track":
        if target != value.target:
            raise ValueError("The keyframe track must target the selected layer")
        replace_track(target, value.property, value.keys)
    elif op == "apply_animation_preset":
        if value.start_ms >= value.end_ms:
            raise ValueError("Preset duration must be positive")
        for name, (first, last, ease) in PRESETS[value.name].items():
            replace_track(target, name, [Keyframe(time_ms=value.start_ms, value=first, ease=ease),
                                         Keyframe(time_ms=value.end_ms, value=last)])
    elif op == "set_camera_keyframes":
        if any(track.target != CAMERA for track in value.tracks):
            raise ValueError("Camera keyframes must target the composition camera")
        state.tracks = [item for item in state.tracks if item.target != CAMERA] + value.tracks
    elif op == "create_motion_component":
        component_allowed(value.component)
        add(Graphic(id=value.id, kind="component", start_ms=value.start_ms, end_ms=value.end_ms,
                    width=.76, height=.58, component=value.component), None, objects)
    elif op == "set_component_properties":
        item = objects[target].item
        if item.kind != "component":
            raise ValueError("Component properties require an existing motion component")
        component_allowed(value, item.component)
        item.component = value
    elif op == "add_transition":
        editable(value.outgoing, objects)
        editable(value.incoming, objects)
        state.transitions.append(value)
    elif op in {"set_transition_duration", "remove_transition"}:
        key = value.id if op == "set_transition_duration" else value
        transition = next((item for item in state.transitions if item.id == key), None)
        if not transition:
            raise ValueError("Unknown transition")
        a, _ = (editable(key, objects) for key in (transition.outgoing, transition.incoming))
        if op == "remove_transition":
            state.transitions.remove(transition)
        else:
            # Keep the outgoing boundary fixed and slip the incoming trim on its source clock.
            from fractions import Fraction

            wanted = a.end - value.duration_ms
            item = objects[transition.incoming].item
            item.source_in_ms += round((wanted - item.start_ms) * Fraction(str(item.speed)))
            item.start_ms = wanted
            transition.start_ms = wanted
            transition.duration_ms = value.duration_ms
    elif op == "set_animation_cue":
        if approved is not None:
            raise ValueError("Cue evidence and approved timestamps must be supplied by the user")
        state.cues = [item for item in state.cues if item.id != value.id] + [value]
    elif op.startswith("synchronize_to_"):
        cue = next((cue for cue in state.cues if cue.id == value.cue_id), None)
        kind = op.removeprefix("synchronize_to_")
        if not cue or cue.kind != kind or cue.provenance == "estimated":
            raise ValueError("Choose an approved or measured cue of the requested kind")
        change(target, value.property, cue.time_ms, value.key.model_copy(update={"time_ms": cue.time_ms}), "add_keyframe")
    elif op == "set_motion_effect":
        state.effects[target] = value
    elif op == "set_ducking":
        if target != value.target:
            raise ValueError("Ducking target must match the selected audio layer")
        state.ducks = [item for item in state.ducks if (item.target, item.start_ms) != (target, value.start_ms)] + [value]
    elif op == "remove_ducking":
        state.ducks = [item for item in state.ducks if (item.target, item.start_ms) != (target, value)]
