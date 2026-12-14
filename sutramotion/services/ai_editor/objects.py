"""Scoped, typed object edits on the canonical revision."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import NAMESPACE_OID, uuid5

from pydantic import Field, TypeAdapter, model_validator

from sutramotion.services.ai_editor.hyperframes.composition import (
    Alignment,
    Animation,
    Color,
    Extension,
    Font,
    Graphic,
    Group,
    ObjectStyle,
    Transform,
    compile_project,
)
from sutramotion.services.ai_editor.motion_components import Component
from sutramotion.services.ai_editor.motion_edits import (
    MotionEdit,
    apply_motion_edit,
    layer_motion,
)
from sutramotion.services.ai_editor.timeline import ID, Clock, Strict, Timeline

Unit = Annotated[float, Field(ge=0, le=1, strict=True)]
Bounds = tuple[Unit, Unit, Unit, Unit]


class Scope(Strict):
    kind: Literal["selection", "range", "project"] = "selection"
    ids: list[ID] = Field(default_factory=list, max_length=24)
    interval: tuple[Clock, Clock] | None = None

    @model_validator(mode="after")
    def bounds(self):
        if len(set(self.ids)) != len(self.ids):
            raise ValueError("Object selection contains duplicate IDs")
        if self.kind == "selection" and not self.ids:
            raise ValueError("Select at least one object")
        if self.kind == "range" and (not self.interval or self.interval[0] >= self.interval[1]):
            raise ValueError("The edit range must have a positive duration")
        return self


class Feedback(Strict):
    timestamp_ms: Clock
    frame: int = Field(ge=0, strict=True)
    region: Bounds | None = None
    candidates: list[ID] = Field(default_factory=list, max_length=24)
    bounds: dict[ID, Bounds] = Field(default_factory=dict, max_length=24)

    @model_validator(mode="after")
    def geometry(self):
        if any(left >= right or top >= bottom for left, top, right, bottom in
               [*self.bounds.values(), *([self.region] if self.region else [])]):
            raise ValueError("Region and object bounds must have positive area")
        return self


class ObjectRequest(Strict):
    scope: Scope
    feedback: Feedback
    instruction: str = Field(min_length=1, max_length=1200)
    depth: Literal["rules", "fast", "professional", "studio"] = "fast"
    tool_budget: int = Field(default=8, ge=1, le=16, strict=True)
    screenshot: str | None = Field(default=None, max_length=360_000)
    image_ids: list[ID] = Field(default_factory=list, max_length=8)
    approved_components: list[Component] = Field(default_factory=list, max_length=4)


class Position(Strict):
    x: Annotated[float, Field(ge=-1, le=1, strict=True)]
    y: Annotated[float, Field(ge=-1, le=1, strict=True)]


class Added(Strict):
    id: ID
    start_ms: Clock
    end_ms: Clock
    text: str = Field(default="", max_length=240)
    color: Color = "#ffffff"
    asset_id: ID | None = None
    shape: Literal["rectangle", "ellipse"] = "rectangle"


class Grouping(Strict):
    id: ID
    ids: list[ID] = Field(min_length=2, max_length=8)


class AnimationEdit(Strict):
    mode: Animation
    delay_ms: int = Field(default=0, ge=0, le=10_000, strict=True)


PROPERTIES = {
    "set_position": Position,
    "set_scale": Annotated[float, Field(ge=.05, le=4, strict=True)],
    "set_rotation": Annotated[float, Field(ge=-360, le=360, strict=True)],
    "set_opacity": Unit,
    "set_text": Annotated[str, Field(min_length=1, max_length=240)],
    "set_font_size": Annotated[float, Field(ge=.02, le=.18, strict=True)],
    "set_font": Font,
    "set_color": Color,
    "set_background": Color,
    "set_alignment": Alignment,
    "set_layer_order": Annotated[int, Field(ge=-256, le=512, strict=True)],
    "set_visibility": Annotated[bool, Field(strict=True)],
    "set_lock": Annotated[bool, Field(strict=True)],
    "add_shape": Added,
    "add_text": Added,
    "add_image": Added,
    "duplicate_object": ID,
    "remove_object": type(None),
    "group_objects": Grouping,
    "ungroup_objects": type(None),
    "set_object_start": Clock,
    "set_object_end": Clock,
    "shift_object_timing": Annotated[int, Field(ge=-14_400_000, le=14_400_000, strict=True)],
    "add_animation": Animation | AnimationEdit,
    "update_animation": Animation | AnimationEdit,
}
ADAPTERS = {op: TypeAdapter(value) for op, value in PROPERTIES.items()}
TRANSFORMS = {"set_position", "set_scale", "set_rotation", "set_opacity"}
TIMING = {"set_object_start", "set_object_end", "shift_object_timing"}
TEXT = {"set_text", "set_font", "set_font_size", "set_alignment"}
ADDITIONS = {"add_shape", "add_text", "add_image"}
STYLE_FIELDS = {"set_font": "font", "set_font_size": "font_scale", "set_color": "color",
                "set_alignment": "alignment", "set_visibility": "visible", "set_layer_order": "order",
                "set_lock": "locked", "add_animation": "animation", "update_animation": "animation"}


class ObjectEdit(Strict):
    op: Literal[
        "set_position", "set_scale", "set_rotation", "set_opacity", "set_text", "set_font_size", "set_font",
        "set_color", "set_background", "set_alignment", "set_layer_order", "set_visibility", "set_lock",
        "add_shape", "add_text", "add_image", "duplicate_object", "remove_object", "group_objects", "ungroup_objects",
        "set_object_start", "set_object_end", "shift_object_timing", "add_animation", "update_animation",
    ]
    id: ID | None = None
    value: Position | Added | Grouping | AnimationEdit | bool | int | float | str | None = None

    @model_validator(mode="after")
    def values(self):
        targetless = self.op in ADDITIONS | {"set_background", "group_objects"}
        if targetless != (self.id is None):
            raise ValueError("Supply an object ID only for an operation that targets an existing object")
        self.value = ADAPTERS[self.op].validate_python(self.value)
        return self


@dataclass
class Object:
    item: object
    kind: str
    start: int
    end: int
    parent: str | None = None
    track: object | None = None

    @property
    def id(self):
        return self.item.id


def index(timeline: Timeline, extension: Extension) -> dict[str, Object]:
    result = {}
    for track in timeline.tracks:
        if track.kind == "video":
            for clip in track.clips:
                result[clip.id] = Object(clip, "picture", clip.start_ms, clip.end_ms, track=track)
        for cue in track.cues:
            result[cue.id] = Object(cue, "caption", cue.start_ms, cue.end_ms, track=track)
    for layer in extension.overlays:
        result[layer.id] = Object(layer, layer.kind, layer.start_ms, layer.end_ms)
        if isinstance(layer, Group):
            for item in layer.children:
                result[item.id] = Object(item, item.kind, layer.start_ms + item.start_ms,
                                         layer.start_ms + item.end_ms, parent=layer.id)
    return result


def style(extension, key):
    return extension.objects.get(key, ObjectStyle())


def transform(extension, obj):
    return getattr(obj.item, "transform", None) or extension.transforms.get(obj.id, Transform())


def unsupported(obj):
    block = set()
    if obj.kind not in {"text", "caption"}:
        block |= TEXT
    if obj.kind not in {"text", "caption", "shape", "svg"}:
        block.add("set_color")
    if obj.kind == "picture":
        block |= TIMING | {"add_animation", "update_animation", "duplicate_object", "remove_object"}
    if obj.kind == "caption":
        block.add("duplicate_object")
    if obj.kind != "composition":
        block.add("ungroup_objects")
    return block


def is_locked(extension, obj, *, own=True):
    return ((own and style(extension, obj.id).locked) or
            (obj.parent and style(extension, obj.parent).locked) or bool(obj.track and obj.track.locked))


def inspect(timeline: Timeline, scope: Scope, feedback: Feedback, assets: dict) -> dict:
    extension = Extension.model_validate(timeline.composition or {})
    objects = index(timeline, extension)
    if set(scope.ids + feedback.candidates + list(feedback.bounds)) - objects.keys():
        raise ValueError("Object selection must belong to this project and revision")
    if scope.interval and scope.interval[1] > timeline.duration_ms:
        raise ValueError("The edit range must fit the timeline")
    frame = feedback.frame
    fps = timeline.profile.fps
    if frame >= (timeline.duration_ms * fps + 999) // 1000 or abs(feedback.timestamp_ms - frame * 1000 / fps) > 1000 / fps + 1:
        raise ValueError("The selected frame does not match the supplied timeline timestamp")
    visible_time = frame * 1000 / fps
    if feedback.region and len(feedback.candidates) > 1 and not scope.ids:
        raise ValueError("Choose which overlapping object the correction should target")
    active_tracks = {track.id for track in timeline.active_tracks()}
    layers = compile_project(timeline, assets, extension, project_id="inspection", revision=0,
                             preview=False, start_ms=None, end_ms=None, max_bytes=0, browser=True).document["layers"]
    order = {layer["id"]: layer["z_index"] for layer in layers if "z_index" in layer}
    ordered = sorted(objects.values(), key=lambda obj: (obj.id not in scope.ids,
                     not obj.start <= visible_time < obj.end, abs(obj.start - visible_time)))
    records = []
    def scene_at(timestamp):
        return next((marker.id for marker in reversed(timeline.markers) if marker.time_ms <= timestamp), extension.id)

    for obj in ordered:
        settings = style(extension, obj.id)
        data = obj.item
        asset_id = getattr(data, "asset_id", None)
        dependencies = ([child.asset_id for child in data.children if child.asset_id] if isinstance(data, Group)
                        else [asset_id] if asset_id else [])
        editable = (set(STYLE_FIELDS) | TRANSFORMS | TIMING | {"set_text", "duplicate_object",
                     "remove_object", "ungroup_objects"}) - unsupported(obj) - {"set_lock"}
        records.append({"id": obj.id, "kind": obj.kind, "scene": scene_at(obj.start),
                        "start_ms": obj.start, "end_ms": obj.end,
                        "parent": obj.parent or extension.id, "layer_order": order.get(obj.id),
                        "track": obj.track.id if obj.track else None, "bounds": feedback.bounds.get(obj.id),
                        "transform": transform(extension, obj).model_dump(), "style": settings.model_dump(),
                        "locked": bool(is_locked(extension, obj)), "text": getattr(data, "text", None),
                        "font_scale": getattr(data, "font_scale", None), "color": getattr(data, "color", None),
                        "animation": settings.animation or getattr(data, "animation", extension.caption_animation),
                        "asset": {"id": asset_id, "kind": assets[asset_id]["kind"]} if asset_id in assets else None,
                        "asset_ids": list(dict.fromkeys(dependencies)),
                        "visible": obj.start <= visible_time < obj.end and settings.visible and
                                   (not obj.track or obj.track.id in active_tracks),
                        "editable": [] if is_locked(extension, obj) else sorted(editable)})
    return {"composition_id": extension.id, "scene": scene_at(visible_time), "feedback": feedback.model_dump(),
            "active_style": {"background": extension.background, "caption_animation": extension.caption_animation},
            "objects": records, "scope": scope.model_dump(), "background": extension.background}


def summarize(timeline: Timeline, edits: list[ObjectEdit]) -> str:
    if not edits:
        return "No changes proposed. Confirm the target or choose an editable property."
    if len(edits) == 1 and edits[0].op == "set_scale":
        edit = edits[0]
        extension = Extension.model_validate(timeline.composition or {})
        obj = index(timeline, extension).get(edit.id)
        if obj:
            change = round(100 * (edit.value / transform(extension, obj).scale - 1))
            if change:
                return f"Scale {obj.id} {abs(change)}% {'smaller' if change < 0 else 'larger'}"
    return f"{len(edits)} validated object {'operation' if len(edits) == 1 else 'operations'}"


EditingOperation = ObjectEdit | MotionEdit


def apply(timeline: Timeline, assets: dict, scope: Scope, edits: list[EditingOperation], *, model=False, approved=()) -> Timeline:
    working = timeline.model_copy(deep=True)
    extension = Extension.model_validate(working.composition or {})
    original = index(working, extension)
    audio = {clip.id for track in working.tracks if track.kind == "audio" for clip in track.clips}
    if set(scope.ids) - original.keys() - audio:
        raise ValueError("Unknown object in the selection")
    if scope.interval and scope.interval[1] > timeline.duration_ms:
        raise ValueError("The edit range must fit the timeline")
    created = set()

    def scoped(start, end):
        if scope.kind == "range" and not scope.interval[0] <= start < end <= scope.interval[1]:
            raise ValueError("Object crosses the selected range. Adjust the range or object timing.")

    def editable(key, objects, *, unlock=False):
        obj = objects.get(key)
        if not obj:
            raise ValueError("Unknown object ID")
        if scope.kind == "selection" and key not in scope.ids and key not in created:
            raise ValueError("The operation falls outside the selected objects")
        if is_locked(extension, obj, own=not unlock):
            raise ValueError("Unlock the object, composition or track before editing")
        if isinstance(obj.item, Group) and any(style(extension, child.id).locked for child in obj.item.children):
            raise ValueError("The group contains a locked object")
        scoped(obj.start, obj.end)
        return obj

    def add(layer, where, objects):
        if layer.id in objects:
            raise ValueError("The new object ID is already in use")
        offset = objects[where].start if where else 0
        scoped(layer.start_ms + offset, layer.end_ms + offset)
        collection = objects[where].item.children if where else extension.overlays
        collection.append(layer)
        created.add(layer.id)

    for edit in edits:
        op, key, value = edit.op, edit.id, edit.value
        objects = index(working, extension)
        if isinstance(edit, MotionEdit):
            apply_motion_edit(extension, working, edit, objects, scope, editable, scoped, add,
                              approved=approved if model else None)
            continue
        if op == "set_background":
            if scope.kind != "project":
                raise ValueError("Background changes require project scope")
            extension.background = value
            continue
        if op in ADDITIONS:
            if scope.kind == "selection":
                raise ValueError("New layers require range or project scope")
            if op == "add_image" and assets.get(value.asset_id, {}).get("kind") != "image":
                raise ValueError("Choose an imported image from this project")
            add(Graphic(kind=op[4:], **value.model_dump()), None, objects)
            continue
        if op == "group_objects":
            members = [editable(item, objects) for item in value.ids]
            if len({item.id for item in members}) != len(members) or any(
                item.parent or not isinstance(item.item, Graphic) for item in members
            ):
                raise ValueError("Select distinct top-level graphics to group")
            members.sort(key=lambda item: extension.overlays.index(item.item))
            start, end = min(item.start for item in members), max(item.end for item in members)
            children = [item.item.model_copy(update={"start_ms": item.start - start, "end_ms": item.end - start})
                        for item in members]
            position = extension.overlays.index(members[0].item)
            extension.overlays = [item for item in extension.overlays if item.id not in value.ids]
            add(Group(id=value.id, kind="composition", start_ms=start, end_ms=end, children=children), None, objects)
            extension.overlays.insert(position, extension.overlays.pop())
            continue
        if op == "set_lock" and model:
            raise ValueError("Agent edits cannot change locks")
        obj = editable(key, objects, unlock=op == "set_lock")
        if op in unsupported(obj):
            raise ValueError(f"{op} is unsupported for {obj.kind}")
        item = obj.item
        if op in TRANSFORMS:
            values = value.model_dump() if op == "set_position" else {op[4:]: value}
            update = transform(extension, obj).model_copy(update=values)
            if isinstance(item, (Graphic, Group)):
                item.transform = update
            else:
                extension.transforms[key] = update
        elif op in STYLE_FIELDS:
            updates = {STYLE_FIELDS[op]: value}
            if isinstance(value, AnimationEdit):
                updates = {"animation": value.mode, "animation_delay_ms": value.delay_ms}
            updated = style(extension, key).model_copy(update=updates)
            if updated == ObjectStyle():
                extension.objects.pop(key, None)
            else:
                extension.objects[key] = updated
        elif op == "set_text":
            item.text = value
        elif op in TIMING:
            offset = objects[obj.parent].start if obj.parent else 0
            if op == "shift_object_timing":
                item.start_ms += value
                item.end_ms += value
                children = item.children if isinstance(item, Group) else []
                targets = {key, *(child.id for child in children)}
                # Group child intervals are relative, but keyframes and component words use the timeline clock.
                if extension.motion and value:
                    for track in extension.motion.tracks:
                        if track.target in targets:
                            for frame in track.keys:
                                frame.time_ms += value
                for layer in children if isinstance(item, Group) else [item]:
                    if isinstance(layer, Graphic) and layer.component:
                        for word in layer.component.words:
                            word.time_ms += value
            elif op == "set_object_start":
                item.start_ms = value - offset
            else:
                item.end_ms = value - offset
            scoped(item.start_ms + offset, item.end_ms + offset)
        elif op == "duplicate_object":
            duplicate = item.model_copy(deep=True, update={"id": value})
            copied_ids = {key: value}
            if isinstance(duplicate, Group):
                for child in duplicate.children:
                    # Preview and commit replay the same patch independently.
                    child_id = uuid5(NAMESPACE_OID, f"sutramotion:{value}:{child.id}").hex
                    copied_ids[child.id] = child_id
                    child.id = child_id
            ids = set(copied_ids.values())
            if len(ids) != len(copied_ids) or ids.intersection(objects):
                raise ValueError("The new object ID is already in use")
            add(duplicate, obj.parent, objects)
            created.update(ids)
            motion = extension.motion
            for source, target in copied_ids.items():
                if source in extension.objects:
                    extension.objects[target] = extension.objects[source].model_copy()
                if motion and source in motion.effects:
                    motion.effects[target] = motion.effects[source].model_copy()
            if motion:
                motion.tracks.extend([
                    track.model_copy(deep=True, update={"target": copied_ids[track.target]})
                    for track in motion.tracks if track.target in copied_ids
                ])
        elif op == "ungroup_objects":
            if (item.transform != Transform() or item.animation != "none" or style(extension, key) != ObjectStyle()
                    or any(layer_motion(extension.motion, key))):
                raise ValueError("Reset the group transform, animation and styling before ungrouping")
            offset = extension.overlays.index(item)
            extension.overlays[offset:offset + 1] = [
                child.model_copy(update={"start_ms": obj.start + child.start_ms, "end_ms": obj.start + child.end_ms})
                for child in item.children]
        elif op == "remove_object":
            collection = (obj.track.cues if obj.track else
                          objects[obj.parent].item.children if obj.parent else extension.overlays)
            collection.remove(item)
            removed_ids = [key, *(child.id for child in item.children)] if isinstance(item, Group) else [key]
            for removed in removed_ids:
                extension.transforms.pop(removed, None)
                extension.objects.pop(removed, None)
            if extension.motion:
                extension.motion.tracks = [track for track in extension.motion.tracks if track.target not in removed_ids]
                for removed in removed_ids:
                    extension.motion.effects.pop(removed, None)
    working.composition = extension.model_dump(mode="json")
    result = Timeline.model_validate(working.model_dump(mode="json"))
    result.check_assets(assets)
    return result


def protect_locked(before: Timeline, after: Timeline):
    """Also guard the existing full-timeline save and typed timeline endpoints."""
    previous = Extension.model_validate(before.composition or {})
    current = Extension.model_validate(after.composition or {})
    old, new = index(before, previous), index(after, current)
    for track in before.tracks:
        if track.locked and any(layer_motion(previous.motion, clip.id) != layer_motion(current.motion, clip.id)
                                for clip in track.clips):
            raise ValueError("Unlock the track before editing its motion")
    for key, obj in old.items():
        settings = style(previous, key)
        if not is_locked(previous, obj):
            continue
        changed = new.get(key)
        if (not changed or obj.item != changed.item or obj.parent != changed.parent or
                (obj.start, obj.end) != (changed.start, changed.end) or
                layer_motion(previous.motion, key) != layer_motion(current.motion, key) or
                transform(previous, obj) != transform(current, changed) or
                settings.model_copy(update={"locked": False}) != style(current, key).model_copy(update={"locked": False})):
            raise ValueError("Unlock the affected objects and tracks before editing")
        if obj.parent and (old[obj.parent].item.transform != new[obj.parent].item.transform or
                           style(previous, obj.parent) != style(current, obj.parent) or
                           layer_motion(previous.motion, obj.parent) != layer_motion(current.motion, obj.parent)):
            raise ValueError("Unlock the affected child before changing its parent")
