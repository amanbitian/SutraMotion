from __future__ import annotations

import base64
import binascii
import json
import os
from collections.abc import Callable
from io import BytesIO
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal, TypeVar
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import Field, StringConstraints, ValidationError

from sutramotion.compile.loader import load_project, save_yaml
from sutramotion.compile.planner import ExplainerParams, FootageParams, compile_plan
from sutramotion.compile.privacy import load_denylist, scan
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.models.base import Strict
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
    Clip,
    prepare_video,
    read_transcript,
    transcribe,
)
from sutramotion.services.projects import rooted_project
from sutramotion.services.script_import import script_storyboard

Media = Annotated[str, StringConstraints(max_length=16_800_000)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
T = TypeVar("T", bound=Strict)


class Brief(Strict):
    idea: str = Field(default="", max_length=2400)
    script: str | None = Field(default=None, min_length=2, max_length=200_000)
    seconds: int = Field(default=30, ge=12, le=120)
    format: Literal["youtube", "reel", "both"] = "youtube"
    renderer: Literal["classic", "threejs"] = "classic"
    style: MotionStyle = MotionStyle()
    reuse_style: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,64}$")
    style_name: str = Field(default="", max_length=64)
    voice: Literal["am_michael", "af_heart", "none"] = "am_michael"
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


class FilmScene(ExplainerParams):
    title: Label
    setup: str = Field(min_length=2, max_length=450)
    explanation: str = Field(min_length=2, max_length=450)
    cards: list[Label] = Field(min_length=1, max_length=4)


class Film(Strict):
    title: str = Field(min_length=3, max_length=100)
    scenes: list[FilmScene] = Field(min_length=2, max_length=10)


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


def _provider(provider: ProviderRef) -> ProviderRef:
    return provider.model_copy(update={
        "base_url": provider.base_url or os.environ.get("SUTRAMOTION_LLM_URL", "http://127.0.0.1:1234/v1"),
        "model": provider.model or os.environ.get("SUTRAMOTION_LLM_MODEL", "sutramotion-storyboard"),
    })


def _draft(provider: ProviderRef, schema: type[T], task: dict,
           validate: Callable[[T], None], *, schema_document: dict | None = None) -> T:
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": json.dumps(task)}]
    scenes = task.get("scenes_in_film", 8)
    max_tokens = 450 + scenes * 170 if schema in {Film, CutFilm} else 850
    for _ in range(3):
        candidate = request_structured(_provider(provider), messages, schema, max_tokens=max_tokens,
                                       schema_document=schema_document)
        try:
            plan = schema.model_validate_json(candidate)
            validate(plan)
            return plan
        except ValidationError as exc:
            errors = [".".join(map(str, error["loc"])) for error in exc.errors()[:8]]
            reason = "Invalid fields: " + ", ".join(errors)
        except ValueError as exc:
            reason = str(exc)
        messages += [{"role": "assistant", "content": candidate},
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


def _storyboard(film: Film, brief: Brief) -> Storyboard:
    scenes = [_story_scene(shot, f"scene_{index:02}", character=brief.character, photo=bool(brief.photo))
              for index, shot in enumerate(film.scenes, 1)]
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
    for path in (root / "projects").glob("*/explainer.json"):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            items.append({**doc, "id": path.parent.name})
        except (OSError, ValueError):
            continue
    items.sort(key=lambda item: (item["series"], item["episode"]), reverse=True)
    return {"styles": STYLES, "projects": items}


def create(root: Path, brief: Brief, plan: FilmPlan | CutFilm | None = None) -> list[dict]:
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

    series = uuid4().hex[:12]
    formats = ["youtube", "reel"] if brief.format == "both" else [brief.format]
    scene_count = min(10, max(2, round(brief.seconds / 9)))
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
                        video_device=brief.video_device,
                        explainer_silent=brief.voice == "none" and not transcript)
        if brief.voice != "none":
            document["providers"]["tts"] = {"name": "kokoro", "voice": brief.voice}
        document["providers"]["align"] = {"name": brief.align}
        def validate_film(film: Film) -> None:
            if plan is None and len(film.scenes) != scene_count:
                raise ValueError(f"Use exactly {scene_count} scenes in the film.")
            if plan is None and any(len(card.split()) > 5 or ":" in card
                                    for scene in film.scenes for card in scene.cards):
                raise ValueError("Use card labels of at most five words, such as 'Send the request'. "
                                 "Leave illustration directions out of labels.")
            story = _storyboard(film, brief)
            words = sum(len(segment.text.split()) for scene in story.scenes for segment in scene.segments)
            if not (word_budget * 0.65 <= words <= word_budget * 1.25):
                raise ValueError(f"The film has {words} narration words. Rewrite all scenes with "
                                 f"about {setup_words} words in each setup and {explain_words} words in each "
                                 f"explanation, counting only narration. Target {word_budget} words total.")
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
            cut = plan or _draft(template.providers.llm, CutFilm, {
                "editorial_brief": brief.idea, "target_seconds": brief.seconds, "transcript": excerpt,
                "task": "Edit an original recorded speaker. Choose clips from the given IDs in source order, "
                        "exactly two distinct clips per scene. Cut repetitions and keep the most useful story beats. "
                        "Write compact titles and animated callout cards. Do not paraphrase the recorded speech.",
            }, check_cut)
            check_cut(cut)
            films = [(cut.title, _cut_story(cut, formats, transcript))]
        else:
            if plan is not None:
                if len(plan.films) != brief.episodes:
                    raise ValueError(f"Provide exactly {brief.episodes} authored films.")
                for film in plan.films:
                    validate_film(film)
                drafts = plan.films
            else:
                schema = Film.model_json_schema()
                schema["properties"]["scenes"].update(minItems=scene_count, maxItems=scene_count)
                shot_schema = schema["$defs"]["FilmScene"]["properties"]
                shot_schema["cards"]["items"]["maxLength"] = 36
                shot_schema["illustration"].update(
                    enum=[motif for motif in shot_schema["illustration"]["enum"] if motif != "none"],
                    default="path",
                )
                for field, limit in (("setup", setup_words), ("explanation", explain_words)):
                    shot_schema[field]["maxLength"] = limit * 6 + 3
                drafts = []
                for index in range(brief.episodes):
                    film = _draft(template.providers.llm, Film, {
                        "idea": brief.idea, "style": STYLES[style.preset]["name"],
                        "seconds_for_film": brief.seconds, "words_for_film": word_budget,
                        "scenes_in_film": scene_count,
                        **({"series_episode": index + 1, "series_total": brief.episodes,
                            "prior_episode_titles": [previous.title for previous in drafts]}
                           if brief.episodes > 1 else {}),
                        "narration": {
                            "setup": f"one short line, {setup_words} words or fewer",
                            "explanation": f"one sentence, {explain_words} words or fewer",
                            "rule": f"Keep all setup and explanation text close to {word_budget} words in total",
                        },
                        "character": brief.character, "has_photo": bool(brief.photo),
                        "narrated": brief.voice != "none",
                    }, validate_film, schema_document=schema)
                    drafts.append(film)
            films = [(film.title, _storyboard(film, brief)) for film in drafts]
        items = []
        try:
            for index, (title, story) in enumerate(films, 1):
                project_id = f"film_{series}_{index}"
                temp = TemporaryDirectory(prefix=".explainer-", dir=parent)
                staged.append(temp)
                target = Path(temp.name)
                save_yaml(target / "project.yaml", {**document, "id": project_id, "title": title})
                save_yaml(target / "storyboard.yaml", story.model_dump(mode="json", by_alias=True, exclude_none=True))
                meta = {"series": series, "episode": index, "episodes": brief.episodes, "title": title,
                        "style": style.model_dump(exclude_none=True), "style_name": brief.style_name.strip(),
                        "formats": formats, "source": "pasted_script" if imported else (
                            "authored" if plan is not None else "local_model"
                        ),
                        "footage": bool(transcript), "renderer": brief.renderer}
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


def revise(root: Path, project_id: str, scene_id: str, revision: Revision,
           replacement: FilmScene | CutScene | None = None) -> dict:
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
                                        for s in story.scenes if s.id != scene.id],
                   "return": "Only the selected scene. Keep it close to its current runtime unless asked otherwise."}
    if transcript:
        instruction["transcript"] = [{"id": clip.id, "text": clip.text} for clip in transcript.values()
                                     if not scan(clip.text, root=root)]
        instruction["return"] = "Return one selected scene with two source clip IDs. Retain spoken audio."
    if replacement is None:
        schema = CutScene if transcript else FilmScene
        replacement = _draft(project.providers.llm, schema, instruction, lambda shot: update(shot))
    revised = update(replacement)
    from sutramotion.services.projects import replace_storyboard

    replace_storyboard(storyboard, revised.model_dump(mode="json", by_alias=True, exclude_none=True), expected=old)
    return {"id": project_id, "scene": scene_id, "formats": project.formats}
