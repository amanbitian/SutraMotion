from __future__ import annotations

import base64
import binascii
import json
import os
import re
from collections.abc import Callable
from copy import deepcopy
from functools import partial
from io import BytesIO
from itertools import pairwise
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal, TypeVar
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import Field, StringConstraints, ValidationError

from sutramotion.compile.loader import load_project, save_yaml
from sutramotion.compile.mentions import unheard
from sutramotion.compile.planner import ExplainerParams, FootageParams, compile_plan
from sutramotion.compile.privacy import load_denylist, scan
from sutramotion.gpu.gateway import counting, tokens
from sutramotion.gpu.gateway import provider as gateway_provider
from sutramotion.engine.hashing import sha256_text
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.worker import stage
from sutramotion.models.base import Strict
from sutramotion.motion_engine.contracts import Manifest
from sutramotion.models.motion_style import STYLES, MotionStyle
from sutramotion.models.project import Project, ProviderRef
from sutramotion.models.storyboard import (
    Scene,
    Segment,
    Storyboard,
    Thumbnail,
    ThumbSource,
)
from sutramotion.services.drafting import request_structured
from sutramotion.services.footage import (
    MEDIA_LIMIT,
    OUT_LIMIT_SECONDS,
    Clip,
    prepare_video,
    read_transcript,
    transcribe,
)
from sutramotion.services.projects import rooted_project
from sutramotion.services.script_import import SENTENCE_BREAK, script_storyboard

Media = Annotated[str, StringConstraints(max_length=16_800_000)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
T = TypeVar("T", bound=Strict)

REEL_SECONDS = 180  # The longest Reel or Short.
LONGEST_SECONDS = 3 * 3600  # A guard against typing mistakes; the narration of a film is mixed in memory.
SINGLE_REQUEST_SCENES = 10  # A longer film is written in parts.
SCENES_PER_PART = 8


STOCK_NARRATORS = {"am_michael", "af_heart"}


class Brief(Strict):
    idea: str = Field(default="", max_length=2400)
    script: str | None = Field(default=None, min_length=2, max_length=200_000)
    seconds: int = Field(default=30, ge=12, le=LONGEST_SECONDS)
    format: Literal["youtube", "reel", "both"] = "youtube"
    renderer: Literal["classic", "threejs"] = "classic"
    three_look: Literal["1.0.0"] | None = None
    motion: Manifest | None = None
    style: MotionStyle = MotionStyle()
    reuse_style: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,64}$")
    style_name: str = Field(default="", max_length=64)
    # A stock Kokoro voice, "none", or the id of a cloned voice profile (VoxCPM2).
    voice: str = Field(default="am_michael", min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.-]+$")
    align: Literal["proportional", "whisperx"] = "proportional"
    video_device: Literal["auto", "cpu"] = "auto"
    render_now: bool = True
    audio: Literal["voice", "score", "cues", "score_and_cues"] = "score"
    episodes: int = Field(default=1, ge=1, le=4)
    character: bool = True
    photo: Media | None = None
    music: Media | None = None
    style_reference: Media | None = None
    footage: Annotated[str, StringConstraints(max_length=MEDIA_LIMIT * 4 // 3)] | None = None
    screen: Annotated[str, StringConstraints(max_length=MEDIA_LIMIT * 4 // 3)] | None = None


class Revision(Strict):
    instruction: str = Field(min_length=3, max_length=1000)
    preview: bool = True


class ApprovedRevision(Strict):
    revision: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    scene: Scene
    preview: bool = True


class FilmScene(ExplainerParams):
    title: Label
    setup: str = Field(min_length=2, max_length=450)
    explanation: str = Field(min_length=2, max_length=450)
    cards: list[Label] = Field(min_length=1, max_length=4)


class Film(Strict):
    title: str = Field(min_length=3, max_length=100)
    scenes: list[FilmScene] = Field(min_length=2, max_length=LONGEST_SECONDS // 12)


class Part(Strict):
    chapter: Label
    covers: str = Field(min_length=10, max_length=240)


class Outline(Strict):
    title: str = Field(min_length=3, max_length=100)
    parts: list[Part] = Field(min_length=2, max_length=LONGEST_SECONDS // 12 // SCENES_PER_PART + 1)


class Narration(Strict):
    setup: str = Field(min_length=2, max_length=450)
    explanation: str = Field(min_length=2, max_length=450)


class FilmPlan(Strict):
    films: list[Film] = Field(min_length=1, max_length=4)


class CutScene(FootageParams):
    title: Label
    cards: list[Label] = Field(min_length=1, max_length=4)


class CutFilm(Strict):
    title: str = Field(min_length=3, max_length=100)
    scenes: list[CutScene] = Field(min_length=1, max_length=10)


SYSTEM = (
    "Write an original animated explainer. Use a short title about the subject. Do not prefix the title "
    "with SutraMotion, an episode number, or a production label. Make the spoken setup a hook or bridge. "
    "The cards are visible labels, each a phrase of up to five words, such as 'Send an order' and 'Get a reply'. "
    "Choose an illustration that depicts what the narrator describes. Use restaurant_request and "
    "restaurant_response for ordering food and receiving a reply in a restaurant example. "
    "Put visual directions in the illustration enum, never in a card. Vary comparisons, "
    "sequences and full-stage focus shots. Use split for a strong relationship between narration and an illustration, "
    "and hero for an opening or closing. Build a coherent arc and give each episode a distinct story. "
    "The same original drawn guide appears when character is enabled. Flag photo only for a scene that benefits "
    "from the supplied image. Never invent statistics, quotes or measurements. Avoid digits, spelled-out "
    "numbers (one, two, three, etc.), performance comparisons, placeholders, and production notes in narration. "
    "Keep narration tight. Where word limits are provided, count the words for each setup and explanation before "
    "returning the final JSON. Use short sentences and put extra detail into the illustration or card labels. "
    "Leave visual beat sound off unless the direction specifically asks for a sound effect at that beat. "
    "For a silent film, write the text as two short on-screen caption beats per scene."
)

# Kinds that the Three.js renderer can draw from any labels. "routes" needs a fixed shape, so it is authored only.
DIAGRAM_KINDS = ["flow", "fork", "tokens", "matrix", "grid", "stack", "groups", "bars", "loss", "rotation", "cache"]
DIAGRAM_GUIDE = (
    "Every scene is drawn as an animated 3D diagram taken from math_diagram, so choose the kind that shows how the "
    "idea in that scene works, and vary the kinds across the film. flow: ordered steps. fork: the first label "
    "splits into the others. tokens: pieces of text turning into vectors. matrix: every item compared with every "
    "other. grid: a masked comparison where later items are hidden. stack: layers built on each other. groups: "
    "sides compared. bars: relative sizes, with one value per label (heights only, never shown as numbers). "
    "loss: stages of improvement down a slope. rotation: directions or vectors turning. cache: a central thing "
    "and what surrounds it. Labels are one to three words each and name concrete things: follow one running "
    "example through the film, so a matrix compares the actual words of a short example sentence. details holds "
    "at most two short formulas or takeaways, such as 'score = query · key'; give the formula whenever a scene "
    "explains a calculation, otherwise null. A scene title names its idea and never the diagram kind. Each part of "
    "a diagram lights up at the moment the narrator names it, so the setup and explanation must say every label "
    "aloud, in the label's own words and in label order. Use labels that can be spoken, not symbols."
)


def _require_diagram(shot_schema: dict) -> None:
    """Make the local model describe a diagram for each scene instead of leaving the visual to chance.

    Bar charts need one value per label, which a validation rule cannot teach a small model reliably, so the
    schema offers only matching shapes and the model cannot produce a mismatch.
    """
    details = {"anyOf": [{"type": "array", "maxItems": 2, "items": {"type": "string", "maxLength": 48}},
                         {"type": "null"}]}

    def variant(kinds: list[str], low: int, high: int, values: dict) -> dict:
        label = {"type": "string", "minLength": 1, "maxLength": 24}
        return {"type": "object", "additionalProperties": False, "required": ["kind", "labels", "values", "details"],
                "properties": {"kind": {"type": "string", "enum": kinds},
                               "labels": {"type": "array", "minItems": low, "maxItems": high, "items": label},
                               "values": values, "details": details}}

    def sizes(count: int) -> dict:
        return {"type": "array", "minItems": count, "maxItems": count,
                "items": {"type": "integer", "minimum": 1, "maximum": 99}}

    shot_schema["properties"]["math_diagram"] = {"anyOf": [
        variant([kind for kind in DIAGRAM_KINDS if kind != "bars"], 2, 5, {"type": "null"}),
        *(variant(["bars"], count, count, sizes(count)) for count in (3, 4)),
    ]}
    shot_schema["required"] = sorted({*shot_schema.get("required", []), "math_diagram"})


def scene_total(seconds: int) -> int:
    """About nine seconds a scene in a short film and twelve in a long one."""
    return max(2, round(seconds / 9)) if seconds <= 90 else max(10, round(seconds / 12))


def part_sizes(scenes: int) -> list[int]:
    """How many scenes each request to the local model writes."""
    if scenes <= SINGLE_REQUEST_SCENES:
        return [scenes]
    count = ceil(scenes / SCENES_PER_PART)
    return [scenes // count + (index < scenes % count) for index in range(count)]


def name_labels(provider: ProviderRef, lines: dict[str, str], labels: list[str],
                problems: Callable[[dict[str, str]], list[str]]) -> dict[str, str] | None:
    """Reword a scene's two lines so the narrator says every diagram label.

    None when they already do, or when the model cannot manage it; the lines then stay as they are.
    """
    if not unheard(labels, " ".join(lines.values())):
        return None
    words = sum(len(line.split()) for line in lines.values())

    def check(narration: Narration) -> None:
        new = narration.model_dump()
        spoken = " ".join(new.values())
        if missing := unheard(labels, spoken):
            raise ValueError(f"Also say these labels, word for word: {', '.join(missing)}.")
        if not words * .8 <= len(spoken.split()) <= words * 1.3 + 6:
            raise ValueError(f"Use about {words} words in total.")
        if broken := problems(new):
            raise ValueError("; ".join(broken))

    try:
        return _draft(provider, Narration, {
            "rewrite": lines, "labels_to_say_in_this_order": labels,
            "task": "Return both lines reworded so that the narrator says every label aloud, using the label's own "
                    "words, in the order given. Keep the meaning and about the same length. Write natural sentences, "
                    "not a list of labels, with normal capital letters. Use no digits and no number words; leave a "
                    "number out of a label that has one.",
        }, check).model_dump()
    except ValueError:
        return None


def _draft(provider: ProviderRef, schema: type[T], task: dict, validate: Callable[[T], None], *,
           schema_document: dict | None = None, attempts: int = 3) -> T:
    system = f"{SYSTEM} {DIAGRAM_GUIDE}" if "diagrams" in task else SYSTEM
    request = [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(task)}]
    messages = request
    scenes = task.get("scenes_in_this_part") or task.get("scenes_in_film", 8)
    max_tokens = 450 + scenes * 170 if schema in {Film, CutFilm} else 850
    if schema is Outline:
        max_tokens = 300 + task["parts_in_film"] * 90
    if "diagrams" in task:
        max_tokens += scenes * 130 if schema is Film else 250
    for _ in range(attempts):
        candidate = request_structured(gateway_provider(provider), messages, schema, max_tokens=max_tokens,
                                       schema_document=schema_document, timeout=max(180, max_tokens // 10))
        try:
            plan = schema.model_validate_json(candidate)
            validate(plan)
            return plan
        except ValidationError as exc:
            errors = [f"{'.'.join(map(str, error['loc']))} ({error['msg']})" for error in exc.errors()[:8]]
            reason = "Invalid fields: " + "; ".join(errors)
        except ValueError as exc:
            reason = str(exc)
        # Only the latest attempt is sent back, so a long part does not outgrow the model's context.
        messages = [*request, {"role": "assistant", "content": candidate},
                    {"role": "user", "content": "Return corrected JSON. " + reason}]
    raise ValueError(f"The local model's storyboard did not pass validation. {reason}")


def _decode(data: str, label: str, limit: int = 12 * 1024**2) -> bytes:
    try:
        result = base64.b64decode(data, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError(f"Invalid {label} upload") from exc
    if not result or len(result) > limit:
        raise ValueError(f"{label.capitalize()} uploads must be at most {limit // 1024**2} MB")
    return result


def _image(data: bytes) -> Image.Image:
    try:
        with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as original:
            if original.width * original.height > 20_000_000:
                raise ValueError("Images must be at most 20 megapixels")
            result = ImageOps.exif_transpose(original).convert("RGB")
            result.thumbnail((1600, 1600))
            return result
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise ValueError("Upload a valid JPEG, PNG, or WebP image") from exc


def _palette(reference: bytes, folder: Path, style: MotionStyle) -> MotionStyle:
    try:
        image = _image(reference)
    except ValueError:
        source, frame = folder / "style-reference", folder / "style-reference.png"
        source.write_bytes(reference)
        try:
            run_ffmpeg(["-f", "mov", "-enable_drefs", "0", "-protocol_whitelist", "file", "-i", str(source), "-an", "-frames:v", "1",
                        "-vf", "scale=320:-2,thumbnail=24", str(frame)], timeout=20)
            image = _image(frame.read_bytes())
        except (RuntimeError, OSError) as exc:
            raise ValueError("Style references must be a supported image or an MP4/MOV video") from exc
    colors = image.resize((64, 64), resample=Image.Resampling.NEAREST).quantize(colors=8)
    palette = colors.getpalette()
    ranked = sorted(colors.getcolors(), reverse=True)
    primary = ranked[0][1]
    secondary = max((index for count, index in ranked if index != primary and count >= 32),
                    key=lambda index: sum((palette[primary * 3 + c] - palette[index * 3 + c])**2 for c in range(3)),
                    default=primary)
    def hex_color(index: int) -> str:
        return "#" + bytes(palette[index * 3:index * 3 + 3]).hex()
    return style.model_copy(update={"background": hex_color(primary), "accent": hex_color(secondary)})


def _story_scene(shot: FilmScene, scene_id: str, *, character: bool, photo: bool) -> Scene:
    params = shot.model_dump(exclude={"title", "setup", "explanation"})
    params.update(character=character, photo=photo and shot.photo)
    return Scene(id=scene_id, template="Explainer", title=shot.title, params=params, segments=[
        Segment(id="setup", cue="establish", text=shot.setup.strip()),
        Segment(id="explanation", cue="explain", text=shot.explanation.strip()),
    ])


def _storyboard(film: Film, brief: Brief, chapters: list[str] | None = None) -> Storyboard:
    scenes = [_story_scene(shot, f"scene_{index:02}", character=brief.character, photo=bool(brief.photo))
              for index, shot in enumerate(film.scenes, 1)]
    if chapters:
        scenes = [scene.model_copy(update={"chapter": chapter}) for scene, chapter in zip(scenes, chapters, strict=True)]
    if brief.photo and not any(scene.params["photo"] for scene in scenes):
        scenes[0].params["photo"] = True
    return Storyboard(scenes=scenes, thumbnails={
        fmt: Thumbnail(title=film.title, **{"from": ThumbSource(scene=scenes[0].id, frame=0)})
        for fmt in ("youtube", "reel") if brief.format in (fmt, "both")
    })


def _cut_scene(shot: CutScene, scene_id: str, transcript: dict[int, Clip]) -> Scene:
    if shot.clips[0] >= shot.clips[1] or any(index not in transcript for index in shot.clips):
        raise ValueError("Every scene must use two available transcript clips in order")
    return Scene(id=scene_id, title=shot.title, template="FootageExplainer",
                 params=shot.model_dump(mode="json", exclude={"title"}), segments=[
                    Segment(id=segment, cue=cue, text=transcript[clip].text)
                    for segment, cue, clip in zip(("setup", "explanation"), ("establish", "explain"), shot.clips)
                 ])


def _ordered_cuts(scenes: list[Scene], transcript: dict[int, Clip]) -> None:
    selected = [transcript[index] for scene in scenes for index in scene.params["clips"]]
    if any(right.start < left.end for left, right in pairwise(selected)):
        raise ValueError("Select non-overlapping transcript clips in source order")


def _cut_story(film: CutFilm, formats: list[str], transcript: dict[int, Clip]) -> Storyboard:
    scenes = [_cut_scene(shot, f"scene_{index:02}", transcript) for index, shot in enumerate(film.scenes, 1)]
    _ordered_cuts(scenes, transcript)
    return Storyboard(scenes=scenes, thumbnails={
        fmt: Thumbnail(title=film.title, **{"from": ThumbSource(scene=scenes[0].id, frame=0)}) for fmt in formats
    })


def _check(root: Path, path: Path, project: Project, story: Storyboard, facts, lexicon) -> None:
    denylist = load_denylist(root)
    if scan(project.title, root=root, denylist=denylist, allow_percentages=project.explainer_script):
        raise ValueError("Remove private values from the title")
    _, issues = compile_plan(project, story, facts, lexicon, path, draft=True)
    errors = [f"{issue.where}: {issue.message}" for issue in issues if issue.severity == "error"]
    if errors:
        raise ValueError(" ".join(errors[:8]))


def catalog(root: Path) -> dict:
    items = []
    spent = tokens()
    for path in (root / "projects").glob("*/explainer.json"):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            items.append({**doc, "id": path.parent.name, "tokens": spent.get(path.parent.name)})
        except (OSError, ValueError):
            continue
    items.sort(key=lambda item: (item["series"], item["episode"]), reverse=True)
    return {"styles": STYLES, "projects": items}


def check_length(brief: Brief) -> None:
    if brief.script is not None:
        return  # The pasted narration sets the length.
    if brief.footage and brief.seconds > OUT_LIMIT_SECONDS:
        raise ValueError(f"A footage edit can run up to {OUT_LIMIT_SECONDS} seconds")
    if brief.format != "youtube" and brief.seconds > REEL_SECONDS:
        raise ValueError(f"A Reel can run up to {REEL_SECONDS} seconds. Choose YouTube for a longer video.")


def create(root: Path, brief: Brief, plan: FilmPlan | CutFilm | None = None, *, series: str | None = None,
           progress: Callable[[float], None] | None = None) -> list[dict]:
    check_length(brief)
    if brief.motion and brief.motion.enabled and brief.footage:
        raise ValueError("Programmable Motion requires an authored narration or explainer idea")
    root = root.resolve()
    parent = root / "projects"
    imported = brief.script is not None
    if imported:
        if not 1 <= len(brief.idea) <= 100:
            raise ValueError("Give the pasted script a title of up to 100 characters")
        if plan is not None or brief.footage or brief.screen or brief.episodes != 1:
            raise ValueError("Create a single film from a pasted script without a footage or plan upload")
    elif len(brief.idea) < 5:
        raise ValueError("Enter an idea or editing direction of at least five characters")
    if brief.screen and not brief.footage:
        raise ValueError("Add a presenter recording before adding an optional screen recording")
    if brief.footage and brief.episodes != 1:
        raise ValueError("Create a footage edit one episode at a time")
    if plan is not None and bool(brief.footage) != isinstance(plan, CutFilm):
        raise ValueError("The authored plan type must match the selected film or footage workflow")
    template, _, facts, lexicon = load_project(parent / "fixture_demo")
    denylist = load_denylist(root)
    if scan(brief.idea, root=root, denylist=denylist, allow_percentages=imported):
        raise ValueError("Remove private values from the explainer brief")
    if imported and scan(brief.script, root=root, denylist=denylist, allow_percentages=True):
        raise ValueError("Remove private values and links from the narration before importing it")
    style = brief.style
    if brief.reuse_style:
        source, _, _, _ = load_project(rooted_project(root, brief.reuse_style))
        if source.motion_style is None:
            raise ValueError("The selected project has no reusable style")
        overrides = brief.style.model_dump(exclude={"preset"}, exclude_none=True)
        style = source.motion_style.model_copy(update=overrides)

    series = series or uuid4().hex[:12]
    formats = ["youtube", "reel"] if brief.format == "both" else [brief.format]
    scene_count = scene_total(brief.seconds)
    word_budget = round(brief.seconds * 2.35 if brief.voice != "none" else brief.seconds * 1.7)
    words_per_scene = round(word_budget / scene_count)
    setup_words = max(4, words_per_scene // 3)
    explain_words = max(8, words_per_scene - setup_words)
    staged = []
    with TemporaryDirectory(prefix=".explainer-media-", dir=parent) as scratch:
        folder = Path(scratch)
        media = folder / "media"
        media.mkdir()
        photo_path, music_path = media / "photo.png", media / "music.wav"
        transcript = {}
        if brief.footage:
            prepare_video(_decode(brief.footage, "footage", MEDIA_LIMIT), media, "presenter", audio=True)
            transcript = transcribe(root, media)
            if brief.screen:
                prepare_video(_decode(brief.screen, "screen recording", MEDIA_LIMIT), media, "screen")
        if brief.photo:
            _image(_decode(brief.photo, "photo")).save(photo_path)
        if brief.music:
            data = _decode(brief.music, "music")
            source = folder / "music"
            source.write_bytes(data)
            if data.startswith(b"RIFF") and data[8:12] == b"WAVE":
                demuxer = "wav"
            elif data.startswith(b"ID3") or (data[0] == 255 and len(data) > 1 and data[1] & 224 == 224):
                demuxer = "mp3"
            else:
                raise ValueError("Music uploads must be WAV or MP3")
            try:
                run_ffmpeg(["-f", demuxer, "-i", str(source), "-vn", "-t", "125", "-ac", "1",
                            "-ar", "48000", str(music_path)], timeout=25)
            except RuntimeError as exc:
                raise ValueError("The music file could not be decoded") from exc
        if brief.style_reference:
            style = _palette(_decode(brief.style_reference, "style reference"), folder, style)
        document = template.model_dump(mode="json", exclude_none=True)
        document.update(formats=formats, motion_style=style.model_dump(exclude_none=True),
                        explainer_audio=brief.audio, explainer_footage=bool(transcript), explainer_script=imported,
                        explainer_renderer="classic" if transcript else brief.renderer,
                        video_device=brief.video_device,
                        explainer_silent=brief.voice == "none" and not transcript)
        if brief.voice != "none":
            if brief.voice in STOCK_NARRATORS:
                document["providers"]["tts"] = {"name": "kokoro", "voice": brief.voice}
            else:
                from sutramotion.services.presenter_profiles import clone_database, voice_reference
                try:
                    voice_reference(clone_database(), brief.voice)
                except (ValueError, OSError, RuntimeError) as exc:
                    raise ValueError(f"Cloned voice unavailable: {exc}") from exc
                document["providers"]["tts"] = {"name": "voxcpm", "voice": brief.voice, "gpu_role": "tts"}
        document["providers"]["align"] = {"name": brief.align}
        def line_problems(film: Film) -> dict[int, list[str]]:
            """Narration rules broken, by scene position."""
            config = Project.model_validate({**document, "id": "pending_film", "title": film.title})
            _, issues = compile_plan(config, _storyboard(film, brief), facts, lexicon, folder, draft=True)
            found: dict[int, list[str]] = {}
            for issue in issues:
                match = re.match(r"scenes\[scene_(\d+)\]\.segments", issue.where)
                if issue.severity == "error" and match:
                    found.setdefault(int(match[1]) - 1, []).append(issue.message)
            return found

        def broken(title: str, scene: FilmScene, lines: dict[str, str]) -> list[str]:
            shot = scene.model_copy(update=lines)
            return line_problems(Film(title=title, scenes=[shot, shot])).get(0, [])

        def reword(film: Film) -> None:
            """Rewrite only the lines that break a rule; a small model rarely clears a whole batch of scenes."""
            for index, problems in line_problems(film).items():
                scene = film.scenes[index]

                def check(narration: Narration) -> None:
                    if left := broken(film.title, scene, narration.model_dump()):
                        raise ValueError("; ".join(left))

                try:
                    lines = _draft(template.providers.llm, Narration, {
                        "rewrite": {"setup": scene.setup, "explanation": scene.explanation}, "problems": problems,
                        "task": "Return both lines with the same meaning and about the same length, rewording only "
                                "what the problems name. Use no digits and no number words.",
                    }, check).model_dump()
                except ValueError:
                    # One stubborn sentence must not lose a long film: leave out what still breaks the rules.
                    clean = {"setup": "Look closely at this idea.", "explanation": "The diagram shows how it works."}
                    lines = {name: " ".join(
                        sentence for sentence in SENTENCE_BREAK.split(getattr(scene, name))
                        if not broken(film.title, scene, {**clean, name: sentence})) or clean[name] for name in clean}
                film.scenes[index] = scene.model_copy(update=lines)

        asked: set[tuple[str, str]] = set()  # lines already offered for rewording, so no scene is tried twice

        def follow_diagrams(film: Film) -> None:
            for index, scene in enumerate(film.scenes):
                lines = {"setup": scene.setup, "explanation": scene.explanation}
                if not scene.math_diagram or tuple(lines.values()) in asked:
                    continue
                asked.add(tuple(lines.values()))
                new = name_labels(template.providers.llm, lines, scene.math_diagram.labels,
                                  partial(broken, film.title, scene))
                if new:
                    film.scenes[index] = scene.model_copy(update=new)
                    asked.add(tuple(new.values()))

        def validate_film(film: Film, count: int = scene_count) -> None:
            budget = word_budget * count / scene_count
            if plan is None and len(film.scenes) != count:
                raise ValueError(f"Use exactly {count} scenes.")
            drawn_in_3d = plan is None and brief.renderer == "threejs"
            if drawn_in_3d:
                # The 3D renderer draws the diagram labels, so cards mirror them instead of being written twice.
                for scene in film.scenes:
                    if scene.math_diagram:
                        scene.cards = scene.math_diagram.labels[:4]
            elif plan is None and any(len(card.split()) > 5 or ":" in card
                                      for scene in film.scenes for card in scene.cards):
                raise ValueError("Use card labels of at most five words, such as 'Send the request'. "
                                 "Leave illustration directions out of labels.")
            if plan is None and brief.renderer == "threejs" and any(
                    scene.title.lower().removeprefix("the ").strip() in DIAGRAM_KINDS for scene in film.scenes):
                raise ValueError("Title each scene after its idea, not after the diagram kind.")
            if plan is None:
                reword(film)
            if drawn_in_3d and brief.voice != "none":
                follow_diagrams(film)
            story = _storyboard(film, brief)
            words = sum(len(segment.text.split()) for scene in story.scenes for segment in scene.segments)
            if not (budget * 0.65 <= words <= budget * 1.25):
                raise ValueError(f"These scenes have {words} narration words. Rewrite all of them with "
                                 f"about {setup_words} words in each setup and {explain_words} words in each "
                                 f"explanation, counting only narration. Target {round(budget)} words total.")
            config = Project.model_validate({**document, "id": "pending_film", "title": film.title})
            _check(root, folder, config, story, facts, lexicon)
        if imported:
            story = script_storyboard(brief.idea, brief.script, formats, character=brief.character, photo=bool(brief.photo))
            config = Project.model_validate({**document, "id": "pending_film", "title": brief.idea})
            _check(root, folder, config, story, facts, lexicon)
            films = [(brief.idea, story)]
        elif transcript:
            def check_cut(candidate: CutFilm) -> None:
                story = _cut_story(candidate, formats, transcript)
                length = sum(transcript[index].end - transcript[index].start
                             for scene in story.scenes for index in scene.params["clips"]) / 30
                if length > brief.seconds * 1.25:
                    raise ValueError(f"The selected clips run {length:.1f} seconds. Target {brief.seconds} seconds.")
                config = Project.model_validate({**document, "id": f"film_{series}_1", "title": candidate.title})
                _check(root, folder, config, story, facts, lexicon)
            excerpt = [{"id": clip.id, "text": clip.text, "seconds": round((clip.end - clip.start) / 30, 1)}
                       for clip in transcript.values() if not scan(clip.text, root=root)]
            with counting(f"film_{series}_1"):
                cut = plan or _draft(template.providers.llm, CutFilm, {
                    "editorial_brief": brief.idea, "target_seconds": brief.seconds, "transcript": excerpt,
                    "task": "Edit an original recorded speaker. Choose clips from the given IDs in source order, "
                            "exactly two distinct clips per scene. Cut repetitions and keep the most useful story "
                            "beats. Write compact titles and animated callout cards. Do not paraphrase the recorded "
                            "speech.",
                }, check_cut)
            check_cut(cut)
            films = [(cut.title, _cut_story(cut, formats, transcript))]
        else:
            chapters: dict[int, list[str]] = {}
            if plan is not None:
                if len(plan.films) != brief.episodes:
                    raise ValueError(f"Provide exactly {brief.episodes} authored films.")
                for film in plan.films:
                    validate_film(film)
                drafts = plan.films
            else:
                schema = Film.model_json_schema()
                if scene_count <= SINGLE_REQUEST_SCENES:
                    schema["properties"]["scenes"].update(minItems=scene_count, maxItems=scene_count)
                shot_schema = schema["$defs"]["FilmScene"]["properties"]
                shot_schema["cards"]["items"]["maxLength"] = 36
                shot_schema["illustration"].update(
                    enum=[motif for motif in shot_schema["illustration"]["enum"] if motif != "none"],
                    default="path",
                )
                for field, limit in (("setup", setup_words), ("explanation", explain_words)):
                    # A floor, because small models otherwise write half the narration asked for. The ceiling is loose
                    # because reaching it cuts a sentence off; the word count above is the real limit.
                    shot_schema[field].update(minLength=limit * 4, maxLength=limit * 10 + 20)
                diagrams = brief.renderer == "threejs"
                if diagrams:
                    _require_diagram(schema["$defs"]["FilmScene"])
                    # The diagram carries the motion; timed callouts are added by hand in the scene editor.
                    schema["$defs"]["FilmScene"]["properties"]["visual_beats"] = {"type": "array", "maxItems": 0}
                sizes = part_sizes(scene_count)
                steps = brief.episodes * (len(sizes) + (len(sizes) > 1))
                done = 0

                def advance() -> None:
                    nonlocal done
                    done += 1
                    if progress:
                        progress(done / steps)

                def request(index: int, count: int, words: int) -> dict:
                    return {
                        "idea": brief.idea, "style": STYLES[style.preset]["name"],
                        **({"series_episode": index + 1, "series_total": brief.episodes,
                            "prior_episode_titles": [previous.title for previous in drafts]}
                           if brief.episodes > 1 else {}),
                        "narration": {
                            "setup": f"one short line of about {setup_words} words",
                            "explanation": f"one or two sentences of about {explain_words} words",
                            "rule": f"Keep all setup and explanation text close to {words} words in total",
                        },
                        "character": brief.character, "has_photo": bool(brief.photo),
                        "narrated": brief.voice != "none",
                        **({"diagrams": "Give every scene its own math_diagram."} if diagrams else {}),
                    }

                def draft_in_parts(index: int) -> Film:
                    def check_outline(outline: Outline) -> None:
                        if len(outline.parts) != len(sizes):
                            raise ValueError(f"Use exactly {len(sizes)} parts.")
                        if any(scan(text, root=root, denylist=denylist)
                               for text in (outline.title, *(part.chapter for part in outline.parts))):
                            raise ValueError("Remove private values from the title and chapter names.")

                    outline_schema = Outline.model_json_schema()
                    outline_schema["properties"]["parts"].update(minItems=len(sizes), maxItems=len(sizes))
                    outline = _draft(template.providers.llm, Outline, {
                        "idea": brief.idea, "parts_in_film": len(sizes), "minutes": round(brief.seconds / 60),
                        "task": "Plan a long explainer before any narration is written. Give a title and the parts in "
                                "teaching order, each with a short chapter name and a sentence or two on what it "
                                "covers. The parts build on each other and do not repeat one another.",
                    }, check_outline, schema_document=outline_schema, attempts=5)
                    advance()
                    scenes: list[FilmScene] = []
                    for number, (part, count) in enumerate(zip(outline.parts, sizes), 1):
                        part_schema = deepcopy(schema)
                        part_schema["properties"]["scenes"].update(minItems=count, maxItems=count)
                        words = round(word_budget * count / scene_count)
                        written = _draft(template.providers.llm, Film, {
                            **request(index, count, words), "film_title": outline.title,
                            "chapters": [item.chapter for item in outline.parts],
                            "write_part": f"{number} of {len(sizes)}",
                            "this_part": part.model_dump(), "scenes_in_this_part": count,
                            "earlier_scene_titles": [scene.title for scene in scenes[-24:]],
                            "continuity": "Write only this part of one continuous film. Greet the viewer only in the "
                                          "first part, sum up only in the last, and do not repeat earlier scenes.",
                        }, partial(validate_film, count=count), schema_document=part_schema, attempts=5)
                        scenes += written.scenes
                        chapters[index] += [part.chapter] * count
                        advance()
                    film = Film(title=outline.title, scenes=scenes)
                    validate_film(film)
                    return film

                drafts = []
                for index in range(brief.episodes):
                    chapters[index] = []
                    with counting(f"film_{series}_{index + 1}"):
                        if len(sizes) > 1:
                            film = draft_in_parts(index)
                        else:
                            film = _draft(template.providers.llm, Film, {
                                **request(index, scene_count, word_budget), "seconds_for_film": brief.seconds,
                                "words_for_film": word_budget, "scenes_in_film": scene_count,
                            }, validate_film, schema_document=schema)
                            advance()
                    drafts.append(film)
            films = [(film.title, _storyboard(film, brief, chapters.get(index)))
                     for index, film in enumerate(drafts)]
        items = []
        try:
            for index, (title, story) in enumerate(films, 1):
                project_id = f"film_{series}_{index}"
                temp = TemporaryDirectory(prefix=".explainer-", dir=parent)
                staged.append(temp)
                target = Path(temp.name)
                save_yaml(target / "project.yaml", {**document, "id": project_id, "title": title})
                save_yaml(target / "storyboard.yaml", story.model_dump(mode="json", by_alias=True, exclude_none=True))
                if brief.three_look and document["explainer_renderer"] == "threejs":
                    from sutramotion.nodes.three_looks import SIDECAR

                    (target / SIDECAR).write_text(json.dumps({"version": brief.three_look}), encoding="utf-8")
                if brief.motion and brief.motion.enabled:
                    from sutramotion.motion_engine.registry import read_manifest

                    (target / "motion").mkdir()
                    save_yaml(target / "motion/manifest.yaml", brief.motion.model_dump(mode="json"))
                    read_manifest(target)
                meta = {"series": series, "episode": index, "episodes": brief.episodes, "title": title,
                        "style": style.model_dump(exclude_none=True), "style_name": brief.style_name.strip(),
                        "formats": formats, "source": "pasted_script" if imported else (
                            "authored" if plan is not None else "local_model"
                        ),
                        "footage": bool(transcript), "renderer": (
                            "programmable" if brief.motion and brief.motion.enabled else document["explainer_renderer"])}
                (target / "explainer.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
                if imported:
                    (target / "script.txt").write_text(brief.script, encoding="utf-8")
                assets = list(media.iterdir())
                if assets:
                    from shutil import copytree

                    copytree(media, target / "media")
                items.append({"id": project_id, **meta})
            for temp, item in zip(staged, items):
                Path(temp.name).rename(parent / item["id"])
        finally:
            for temp in staged:
                temp.cleanup()
    return items


def _neighbours(scenes: list[Scene], scene: Scene, reach: int = 8) -> list[Scene]:
    """The scenes around an edit; the whole of a long film would not fit in one request."""
    at = scenes.index(scene)
    return [*scenes[max(0, at - reach):at], *scenes[at + 1:at + 1 + reach]]


def revise(root: Path, project_id: str, scene_id: str, revision: Revision,
           replacement: FilmScene | CutScene | None = None, *, propose: bool = False) -> dict:
    root = root.resolve()
    path = rooted_project(root, project_id)
    if not (path / "explainer.json").is_file():
        raise ValueError("Choose an animated explainer project")
    storyboard = path / "storyboard.yaml"
    old = storyboard.read_bytes()
    project, story, facts, lexicon = load_project(path)
    scene = next((scene for scene in story.scenes if scene.id == scene_id and scene.template in {"Explainer", "FootageExplainer"}), None)
    if scene is None:
        raise ValueError("The selected scene is unavailable")
    if scan(revision.instruction, root=root, denylist=load_denylist(root)):
        raise ValueError("Remove private values from the edit instruction")
    transcript = read_transcript(path / "media" / "transcript.json") if project.explainer_footage else {}
    def update(shot: FilmScene | CutScene) -> Storyboard:
        if transcript:
            proposed = _cut_scene(shot, scene.id, transcript)
        else:
            proposed = _story_scene(shot, scene.id, character=shot.character,
                                    photo=(path / "media" / "photo.png").is_file())
        proposed = proposed.model_copy(update={"chapter": scene.chapter})
        new_story = story.model_copy(update={
            "scenes": [proposed if existing.id == scene.id else existing for existing in story.scenes],
        })
        if transcript:
            _ordered_cuts(new_story.scenes, transcript)
        _check(root, path, project, new_story, facts, lexicon)
        return new_story
    instruction = {"instruction": revision.instruction, "film": project.title,
                   "scene_to_edit": scene.model_dump(mode="json"),
                   "adjacent_context": [{"title": s.title, "summary": s.segments[0].text}
                                        for s in _neighbours(story.scenes, scene)],
                   "return": "Only the selected scene. Keep it close to its current runtime unless asked otherwise. "
                             "Copy every field the instruction does not ask you to change."}
    if transcript:
        instruction["transcript"] = [{"id": clip.id, "text": clip.text} for clip in transcript.values()
                                     if not scan(clip.text, root=root)]
        instruction["return"] = "Return one selected scene with two source clip IDs. Retain spoken audio."
    if replacement is None:
        schema = CutScene if transcript else FilmScene
        schema_document = None
        if project.explainer_renderer == "threejs" and not transcript:
            schema_document = FilmScene.model_json_schema()
            _require_diagram(schema_document)
            instruction["diagrams"] = ("Keep a math_diagram that matches the revised narration, and have the narrator "
                                       "say each of its labels aloud in order.")
        with counting(project_id, "AI edit"):
            replacement = _draft(project.providers.llm, schema, instruction, lambda shot: update(shot),
                                 schema_document=schema_document)
    revised = update(replacement)
    if propose:
        return {"revision": sha256_text(old.decode("utf-8")), "before": scene.model_dump(mode="json"),
                "scene": next(item for item in revised.scenes if item.id == scene_id).model_dump(mode="json")}
    from sutramotion.services.projects import replace_storyboard

    replace_storyboard(storyboard, revised.model_dump(mode="json", by_alias=True, exclude_none=True), expected=old)
    return {"id": project_id, "scene": scene_id, "formats": project.formats}


def apply_revision(root: Path, project_id: str, scene_id: str, approval: ApprovedRevision) -> dict:
    from sutramotion.services.projects import write_storyboard

    path = rooted_project(root, project_id)
    if not (path / "explainer.json").is_file():
        raise FileNotFoundError(project_id)
    project, story, facts, lexicon = load_project(path)
    original = next((item for item in story.scenes if item.id == scene_id), None)
    if original is None or approval.scene.id != scene_id or approval.scene.template != original.template:
        raise ValueError("The proposed edit must match the selected scene")
    updated = story.model_copy(update={"scenes": [approval.scene if item.id == scene_id else item
                                                for item in story.scenes]})
    if project.explainer_footage:
        _ordered_cuts(updated.scenes, read_transcript(path / "media" / "transcript.json"))
    _check(root, path, project, updated, facts, lexicon)
    write_storyboard(root, project_id, updated.model_dump(mode="json", by_alias=True, exclude_none=True), approval.revision)
    return {"id": project_id, "scene": scene_id, "formats": project.formats}


def queue_local_film(queue: JobQueue, brief: Brief) -> dict:
    if brief.episodes != 1 or any((brief.footage, brief.screen, brief.photo, brief.music, brief.style_reference)):
        raise ValueError("Queue one film without uploaded media")
    if len(brief.idea) < (1 if brief.script else 5):
        raise ValueError("Enter a film title or describe the video you want to make")
    check_length(brief)
    project_id = f"film_{uuid4().hex[:12]}_1"
    formats = ["youtube", "reel"] if brief.format == "both" else [brief.format]
    payload = brief.model_dump(mode="json", exclude={"three_look"} if brief.three_look is None else None)
    job_id = queue.enqueue(project_id, formats, payload, kind="explainer_create")
    return {"id": project_id, "job_id": job_id, "state": "queued"}


def run_local_film(root: Path, queue: JobQueue, job: dict) -> None:
    from sutramotion.services.builds import run_build

    payload = json.loads(job["payload"])
    payload.pop("_motion_channel", None)
    narration_rules = payload.pop("_motion_narration_rules", None)
    motion_revision = payload.pop("_motion_revision", None)
    brief = Brief.model_validate(payload)
    project_id = job["project_id"]
    with stage(queue, job["id"], "Plan narration and scenes"):
        try:
            rooted_project(root, project_id)
        except FileNotFoundError:
            if not os.environ.get("SUTRAMOTION_SKIP_MODEL_CONTRACT"):
                from sutramotion.gpu import model_contract

                model_contract.ensure_loaded()  # Fail now, with the real reason, not after scene work.
            create(root, brief, series=project_id.split("_")[1],
                   progress=partial(queue.node_progress, job["id"], "Plan narration and scenes"))
        if narration_rules:
            from sutramotion.motion_engine.production import enforce_narration

            enforce_narration(rooted_project(root, project_id), **narration_rules)
    if brief.render_now:
        from sutramotion.motion_engine.revisions import revision

        if brief.motion and brief.motion.enabled and motion_revision is None:
            pinned = revision(rooted_project(root, project_id))
            if pinned is None:
                raise ValueError("The queued explainer's motion settings are missing or disabled")
            motion_revision = queue.pin_motion_revision(job["id"], pinned)
        elif motion_revision is None:
            motion_revision = ""
        run_build(root, project_id, json.loads(job["formats"]), preview=True, db_path=queue.db_path,
                  progress=partial(queue.node_state, job["id"]), motion_revision=motion_revision)
