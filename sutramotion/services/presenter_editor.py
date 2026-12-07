"""Versioned presenter films, immutable render snapshots and scene composition."""
from __future__ import annotations

import json
import io
import shutil
import sqlite3
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from PIL import Image, ImageOps
from pydantic import Field, StringConstraints, model_validator

from sutramotion.engine.cache import Cache
from sutramotion.engine.hashing import file_sha256, stable_hash
from sutramotion.jobs.cancellation import checkpoint
from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.worker import stage
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.models.base import Strict
from sutramotion.services.presenter_composition import compose, output_path
from sutramotion.services.presenter_generation import versions
from sutramotion.services.presenter_profiles import clone_database, rendered_asset

AssetID = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1600)]


class Scene(Strict):
    render: AssetID | None = None
    presenter: AssetID | None = None
    photo: AssetID | None = None
    recording: AssetID | None = None
    source_start: float = Field(default=0, ge=0, le=120)
    source_end: float | None = Field(default=None, gt=0, le=120)
    voice: AssetID | None = None
    adapter: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")
    language: Literal["en", "hi", "es", "fr", "de", "it", "pt"] = "en"
    text: Text = ""
    caption: Annotated[str, StringConstraints(strip_whitespace=True, max_length=240)] = ""
    background: AssetID | None = None
    layout: Literal["full", "side", "bubble", "off"] = "bubble"
    color: Color | None = None
    key_color: Color | None = None

    @model_validator(mode="after")
    def validate_source(self):
        if sum(value is not None for value in (self.render, self.presenter, self.photo, self.recording)) != 1:
            raise ValueError("Choose exactly one source for each scene")
        if not self.render and not self.text:
            raise ValueError("Generated scenes need narration")
        if self.render and self.voice:
            raise ValueError("Existing renders keep their original narration")
        if self.adapter and not self.voice:
            raise ValueError("Choose the voice profile associated with this adapter")
        if self.recording and (self.source_end is None or self.source_end <= self.source_start):
            raise ValueError("Recording scenes require a valid start and end")
        return self


class Film(Strict):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    format: Literal["youtube", "reel"] = "youtube"
    brand_color: Color = "#21162e"
    brand_logo: AssetID | None = None
    template: bool = False
    pronunciation: dict[Annotated[str, StringConstraints(min_length=1, max_length=60)], Text] = Field(
        default_factory=dict, max_length=50)
    scenes: list[Scene] = Field(min_length=1, max_length=24)


def personalize(film: Film, csv_text: str) -> list[Film]:
    from sutramotion.services.presenter_batch import csv_rows, substitute

    fields = [film.title, *(value for scene in film.scenes for value in (scene.text, scene.caption))]
    films = []
    for row in csv_rows(fields, csv_text):
        document = film.model_dump()
        document.update(title=substitute(film.title, row), template=False)
        for scene in document["scenes"]:
            scene["text"] = substitute(scene["text"], row)
            scene["caption"] = substitute(scene["caption"], row)
        films.append(Film.model_validate(document))
    return films


def project_rows(db: sqlite3.Connection) -> list[dict]:
    rows = db.execute("""SELECT p.id,p.revision,p.document FROM presenter_projects p
        WHERE p.revision=(SELECT max(revision) FROM presenter_projects WHERE id=p.id)
        ORDER BY p.created_at DESC LIMIT 100""")
    return [{"id": row[0], "revision": row[1], **json.loads(row[2])} for row in rows]


def save_project(queue: JobQueue, film: Film, owner: int, project_id: str | None, expected: int) -> dict:
    project_id = project_id or uuid4().hex
    with closing(queue.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("SELECT max(revision) FROM presenter_projects WHERE id=?", (project_id,)).fetchone()[0]
        if (current or 0) != expected:
            raise ValueError("Project changed. Reload its latest revision before saving.")
        revision = expected + 1
        db.execute("INSERT INTO presenter_projects VALUES(?,?,?,?,?)",
                   (project_id, revision, film.model_dump_json(), owner, datetime.now(UTC).isoformat()))
    return {"id": project_id, "revision": revision, **film.model_dump()}


def asset_path(root: Path, db: sqlite3.Connection, asset_id: str, *, likeness: str | None = None) -> Path:
    row = db.execute("SELECT kind, consent FROM presenter_assets WHERE id=?", (asset_id,)).fetchone()
    if not row or (likeness and (row[0] != likeness or not row[1])):
        raise ValueError("Choose an imported likeness with recorded permission" if likeness else "Media asset was not found")
    suffix = {"image":".png", "audio":".wav"}.get(row[0], ".mp4")
    path = root / "data/presenter-studio/media" / f"{asset_id}{suffix}"
    if not path.is_file():
        raise ValueError("Media asset file is missing")
    return path


def import_media(root: Path, queue: JobQueue, data: bytes, name: str, kind: str, consent: str, owner: int) -> dict:
    folder = root / "data/presenter-studio/media"
    folder.mkdir(parents=True, exist_ok=True)
    asset_id = uuid4().hex
    suffix = {"image":".png", "audio":".wav"}.get(kind, ".mp4")
    target = folder / f"{asset_id}{suffix}"
    try:
        with tempfile.TemporaryDirectory(dir=folder) as directory:
            work = Path(directory)
            if kind == "image":
                try:
                    with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as image:
                        if image.width * image.height > 20_000_000:
                            raise ValueError("Image exceeds 20 megapixels")
                        prepared = ImageOps.exif_transpose(image).convert("RGBA")
                        prepared.thumbnail((1920, 1920))
                        prepared.save(work / "asset.png")
                except (OSError, Image.DecompressionBombError) as exc:
                    raise ValueError("Choose a valid PNG, JPEG or WebP image") from exc
                (work / "asset.png").replace(target)
            elif kind == "audio":
                source = work / "upload"
                source.write_bytes(data)
                # Explicit demuxers avoid treating an upload as a playlist.
                audio_format = ({"wav":"wav", "mp3":"mp3", "m4a":"mov", "webm":"matroska",
                                 "flac":"flac", "ogg":"ogg"}.get(Path(name).suffix.lower().lstrip(".")))
                if not audio_format:
                    raise ValueError("Choose WAV, MP3, M4A, WebM, FLAC or Ogg audio")
                options = ["-enable_drefs", "0"] if audio_format == "mov" else []
                run_ffmpeg(["-protocol_whitelist", "file", "-f", audio_format, *options, "-i", str(source),
                            "-map", "0:a:0", "-t", "120", "-vn", "-ac", "1", "-ar", "48000",
                            str(work / "reference.wav")], timeout=120)
                (work / "reference.wav").replace(target)
            else:
                from sutramotion.services.footage import prepare_video

                prepare_video(data, work, "asset", audio=(kind == "recording")).replace(target)
                if kind == "recording":
                    (work / "asset.wav").replace(target.with_suffix(".wav"))
            with closing(queue.connect()) as db:
                db.execute("INSERT INTO presenter_assets VALUES(?,?,?,?,?)", (asset_id, name, kind, consent, owner))
    except BaseException:
        target.unlink(missing_ok=True)
        if kind == "recording":
            target.with_suffix(".wav").unlink(missing_ok=True)
        raise
    return {"id": asset_id, "name": name, "kind": kind, "authorized_photo": bool(consent)}


def snapshot(root: Path, queue: JobQueue, film: Film) -> dict:
    from sutramotion.services.presenter_training import completed_adapter

    selections = []
    with closing(queue.connect()) as db:
        if film.brand_logo and asset_path(root, db, film.brand_logo).suffix != ".png":
            raise ValueError("Choose an image for the brand logo")
        for scene in film.scenes:
            if scene.background:
                if asset_path(root, db, scene.background).suffix not in {".png", ".mp4"}:
                    raise ValueError("Choose an image or video background")
            if scene.render:
                rendered_asset(clone_database(), scene.render)
            if scene.photo:
                asset_path(root, db, scene.photo, likeness="image")
            if scene.recording:
                asset_path(root, db, scene.recording, likeness="recording")
            selection = versions(queue.db_path, scene.voice, scene.presenter) if scene.voice or scene.presenter else {}
            if scene.adapter:
                completed_adapter(root, queue, scene.adapter, scene.voice, selection["voice_version"])
            selections.append(selection)
    return {"film": film.model_dump(), "versions": selections}


def render_film(root: Path, queue: JobQueue, job: dict, request: dict) -> None:
    import re
    import soundfile as sf
    from sutramotion.providers.presenter import musetalk
    from sutramotion.providers.tts import espeak, kokoro, voxcpm
    from sutramotion.services.presenter_training import completed_adapter

    film = Film.model_validate(request["film"])
    if snapshot(root, queue, film)["versions"] != request["versions"]:
        raise ValueError("A profile version changed. Review the project before queuing it again.")
    output = output_path(root, job["id"])
    output.parent.mkdir(parents=True, exist_ok=True)
    cache = Cache(root / "cache/presenter-studio")
    with closing(queue.connect()) as db:
        logo = asset_path(root, db, film.brand_logo) if film.brand_logo else None
    with tempfile.TemporaryDirectory(prefix="film-", dir=output.parent) as directory:
        work = Path(directory)
        clips, subtitles = [], []
        elapsed = 0.0
        for index, scene in enumerate(film.scenes):
            with stage(queue, job["id"], f"Render scene {index + 1}"):
                with closing(queue.connect()) as db:
                    bg = asset_path(root, db, scene.background) if scene.background else None
                    photo = asset_path(root, db, scene.photo, likeness="image") if scene.photo else None
                    recording = asset_path(root, db, scene.recording, likeness="recording") if scene.recording else None
                source = rendered_asset(clone_database(), scene.render) if scene.render else None
                text = scene.text
                for original, spoken in film.pronunciation.items():
                    text = re.sub(rf"(?<!\w){re.escape(original)}(?!\w)", lambda _: spoken, text)
                clip = work / f"scene-{index}.mp4"
                if source is None:
                    selected = request["versions"][index]
                    if selected != versions(queue.db_path, scene.voice, scene.presenter):
                        raise ValueError("A profile changed during the render")
                    audio = work / "speech.wav"
                    if scene.voice:
                        adapter = (completed_adapter(root, queue, scene.adapter, scene.voice, selected["voice_version"])
                                   if scene.adapter else None)
                        voxcpm.synthesize(root / "projects", text, audio, {"voice": scene.voice}, db_path=queue.db_path,
                                          expected_version=selected["voice_version"], checkpoint_file=adapter)
                    elif scene.language == "en":
                        try:
                            kokoro.synthesize(text, audio)
                        except RuntimeError:
                            espeak.synthesize(text, audio)
                    else:
                        espeak.synthesize(text, audio, voice=scene.language)
                    if recording:
                        duration = scene.source_end - scene.source_start
                        info = sf.info(audio)
                        tempo = info.duration / duration
                        if not 0.5 <= tempo <= 2:
                            raise ValueError(f"Scene {index + 1} translation is too long or short for its source. Edit its narration.")
                        fitted = work / "fitted.wav"
                        run_ffmpeg(["-i", str(audio), "-af", f"atempo={tempo},apad", "-t", str(duration),
                                    "-ar", "48000", str(fitted)], timeout=60)
                        audio = fitted
                    source = work / f"generated-{index}.mp4"
                    if scene.layout == "off":
                        run_ffmpeg(["-f", "lavfi", "-i", "color=black:s=320x240:r=30", "-i", str(audio),
                                    "-c:v", "libx264", "-c:a", "aac", "-shortest", str(source)], timeout=120)
                    else:
                        musetalk.render(scene.presenter, audio, source, photo=photo, recording=recording,
                                        source_span=(scene.source_start, scene.source_end) if recording else None,
                                        expected_version=selected.get("presenter_version"))
                key = stable_hash([file_sha256(source), file_sha256(bg) if bg else None, scene.layout,
                                   scene.color or film.brand_color, scene.key_color, film.format,
                                   file_sha256(logo) if logo else None, "composer-v2"])[:32]
                with cache.lock("scene", key):
                    if not cache.valid("scene", key):
                        compose(source, work / "scene.mp4", scene.layout, scene.color or film.brand_color, background=bg,
                                portrait=film.format == "reel", editor=True, key_color=scene.key_color, logo=logo)
                        cache.commit("scene", key, work, ["scene.mp4"])
                    cached = cache.entry("scene", key) / "scene.mp4"
                    shutil.copyfile(cached, clip)
                clips.append(clip.name)
                timing = work / "timing.wav"
                run_ffmpeg(["-i", str(clip), "-map", "0:a:0", "-c:a", "pcm_s16le", str(timing)], timeout=60)
                info = sf.info(timing)
                duration = info.frames / info.samplerate
                if scene.caption or (not scene.render and scene.text):
                    subtitles.append((elapsed, elapsed + duration, scene.caption or scene.text))
                elapsed += duration
        with stage(queue, job["id"], "Export presenter film"):
            (work / "scenes.txt").write_text("".join(f"file '{name}'\n" for name in clips), encoding="utf-8")
            options = []
            if subtitles:
                (work / "captions.srt").write_text("\n\n".join(
                    f"{i}\n{_srt(start)} --> {_srt(end)}\n{' '.join(text.split())}"
                    for i, (start, end, text) in enumerate(subtitles, 1)) + "\n", encoding="utf-8")
                options = ["-i", "captions.srt", "-map", "0:v", "-map", "0:a", "-map", "1:s", "-c:s", "mov_text"]
            run_ffmpeg(["-f", "concat", "-safe", "1", "-i", "scenes.txt", *options, "-c:v", "copy",
                        "-c:a", "aac", "-metadata", f"title={film.title}",
                        "-metadata", "comment=AI-generated presenter video", "-movflags", "+faststart", "film.mp4"],
                       cwd=work, timeout=1800)
            checkpoint()
            (work / "film.mp4").replace(output)


def _srt(seconds: float) -> str:
    whole, ms = divmod(round(seconds * 1000), 1000)
    minutes, sec = divmod(whole, 60)
    hour, minute = divmod(minutes, 60)
    return f"{hour:02d}:{minute:02d}:{sec:02d},{ms:03d}"
