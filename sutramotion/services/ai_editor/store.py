"""Owned projects, atomic revisions, and resumable original-media uploads."""
from __future__ import annotations

import json
import os
import shutil
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from sutramotion.engine.locking import file_lock
from sutramotion.jobs.cancellation import checkpoint
from sutramotion.jobs.queue import EDITOR_JOB_KINDS, JobQueue
from sutramotion.services.ai_editor import media
from sutramotion.services.ai_editor.timeline import Timeline
from sutramotion.util.paths import rooted_path

CHUNK_BYTES = 8 * 1024**2


class Conflict(ValueError):
    pass


def now() -> str:
    return datetime.now(UTC).isoformat()


def write_json(path: Path, value: dict) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class Store:
    def __init__(self, root: Path, queue: JobQueue):
        self.root = root.resolve()
        self.queue = queue

    @property
    def directory(self) -> Path:
        path = self.root / "data" / "ai-editor"
        if path.resolve() != path:
            raise ValueError("Editor data directory cannot be redirected")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def path(self, relative: str) -> Path:
        base = self.directory
        path = rooted_path(base, relative)
        if path != base / relative:
            raise ValueError("Editor paths cannot be redirected")
        return path

    def project(self, db, project_id: str, actor: dict | None = None) -> dict:
        row = db.execute("SELECT * FROM editor_projects WHERE id=?", (project_id,)).fetchone()
        if row is None or (actor and actor["role"] != "owner" and row["owner_id"] != actor["id"]):
            raise LookupError("Editor project not found")
        return dict(row)

    def list_projects(self, actor: dict) -> list[dict]:
        predicate, values = ("", ()) if actor["role"] == "owner" else ("WHERE owner_id=?", (actor["id"],))
        with closing(self.queue.connect()) as db:
            return [dict(row) for row in db.execute(f"SELECT * FROM editor_projects {predicate} ORDER BY updated_at DESC", values)]

    def create(self, title: str, actor: dict) -> dict:
        title = title.strip()
        if not 1 <= len(title) <= 160:
            raise ValueError("Provide a project title of up to 160 characters")
        project_id, created = "edit-" + uuid4().hex, now()
        with closing(self.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO editor_projects VALUES(?,?,?,?,?,?)", (project_id, actor["id"], title, 0, created, created))
            db.execute("INSERT INTO editor_revisions VALUES(?,?,?,?,?,?,NULL)",
                       (project_id, 0, Timeline().model_dump_json(), "Created project", actor["id"], created))
        return self.get(project_id, actor)

    def assets(self, db, project_id: str) -> dict[str, dict]:
        rows = db.execute("SELECT * FROM editor_assets WHERE project_id=? ORDER BY created_at,id", (project_id,))
        assets = {}
        for row in rows:
            item = dict(row)
            item.update(json.loads(item.pop("metadata")), state="ready")
            assets[item["id"]] = item
        return assets

    def timeline(self, db, project_id: str, revision: int) -> Timeline:
        row = db.execute("SELECT timeline FROM editor_revisions WHERE project_id=? AND revision=?", (project_id, revision)).fetchone()
        if row is None:
            raise LookupError("Editor revision not found")
        return Timeline.model_validate_json(row["timeline"])

    def get(self, project_id: str, actor: dict) -> dict:
        with closing(self.queue.connect()) as db:
            project = self.project(db, project_id, actor)
            timeline = self.timeline(db, project_id, project["revision"])
            return {**project, "timeline": timeline.model_dump(), "assets": list(self.assets(db, project_id).values())}

    def revisions(self, project_id: str, actor: dict) -> list[dict]:
        with closing(self.queue.connect()) as db:
            self.project(db, project_id, actor)
            return [dict(row) for row in db.execute(
                "SELECT revision,label,author_id,created_at,restored_from FROM editor_revisions "
                "WHERE project_id=? ORDER BY revision DESC LIMIT 500", (project_id,))]

    def revision_detail(self, project_id: str, actor: dict, revision: int) -> dict:
        with closing(self.queue.connect()) as db:
            self.project(db, project_id, actor)
            return {"revision": revision, "timeline": self.timeline(db, project_id, revision).model_dump()}

    def notes(self, project_id: str, actor: dict, revision: int) -> list[dict]:
        with closing(self.queue.connect()) as db:
            self.project(db, project_id, actor)
            self.timeline(db, project_id, revision)
            return [dict(row) for row in db.execute("SELECT * FROM editor_review_notes "
                    "WHERE project_id=? AND revision=? ORDER BY time_ms,created_at LIMIT 500", (project_id, revision))]

    def add_note(self, project_id: str, actor: dict, revision: int, time_ms: int, body: str) -> dict:
        with closing(self.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self.project(db, project_id, actor)
            timeline = self.timeline(db, project_id, revision)
            if not body.strip() or not 0 <= time_ms < timeline.duration_ms:
                raise ValueError("Provide a note and a playhead time inside the saved revision")
            if db.execute("SELECT count(*) FROM editor_review_notes WHERE project_id=? AND revision=?",
                          (project_id, revision)).fetchone()[0] >= 500:
                raise Conflict("This revision has reached its review notes limit")
            entry = {"id": uuid4().hex, "project_id": project_id, "revision": revision, "time_ms": time_ms,
                     "body": body.strip(), "author_id": actor["id"], "created_at": now(), "resolved_at": None}
            db.execute("INSERT INTO editor_review_notes VALUES(:id,:project_id,:revision,:time_ms,:body,:author_id,:created_at,:resolved_at)", entry)
        return entry

    def resolve_note(self, project_id: str, actor: dict, note_id: str) -> dict:
        with closing(self.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self.project(db, project_id, actor)
            row = db.execute("UPDATE editor_review_notes SET resolved_at=coalesce(resolved_at,?) "
                             "WHERE project_id=? AND id=? RETURNING *", (now(), project_id, note_id)).fetchone()
            if row is None:
                raise LookupError("Review note not found")
        return dict(row)

    def save(self, project_id: str, actor: dict, expected: int, timeline: Timeline | None, label: str,
             *, restore: int | None = None, skill_job: str | None = None, autonomous: bool = False,
             skill_note: str = "") -> dict:
        with closing(self.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            project = self.project(db, project_id, actor)
            self.expect(project, expected)
            current = self.timeline(db, project_id, expected)
            if skill_job:
                row = db.execute("SELECT jobs.state,jobs.payload,editor_job_results.document FROM jobs "
                                 "JOIN editor_job_results ON editor_job_results.job_id=jobs.id "
                                 "WHERE jobs.id=? AND jobs.project_id=? AND jobs.kind='editor_skill_run'",
                                 (skill_job, project_id)).fetchone()
                if not row or row["state"] != ("running" if autonomous else "completed"):
                    raise LookupError("Skill draft is unavailable")
                payload, result = json.loads(row["payload"]), json.loads(row["document"])
                if payload["actor_id"] != actor["id"]:
                    raise LookupError("Skill draft is unavailable")
                self.expect(project, payload["revision"])
                if db.execute("SELECT 1 FROM editor_skill_decisions WHERE job_id=?", (skill_job,)).fetchone():
                    raise Conflict("This skill draft already has a decision")
                technical = result["technical"]
                if technical["state"] != "passed" or (autonomous and (
                    payload["request"]["mode"] != "autonomous" or technical["output"] != "verified"
                )):
                    raise Conflict("Technical acceptance must pass before applying this draft")
                if autonomous and payload["request"].get("use_critic"):
                    from sutramotion.services.ai_editor.critic import autonomous_hold

                    if hold := autonomous_hold(result["editorial"].get("visual_review", {})):
                        raise Conflict(hold)
                timeline = Timeline.model_validate(result["timeline"])
                label = f"Skill draft · {result['skill']['id']} {result['skill']['version']}"
            if restore is not None:
                timeline = self.timeline(db, project_id, restore)
            if timeline is None:
                raise ValueError("Supply a timeline or revision to restore")
            timeline.check_assets(self.assets(db, project_id))
            self.verify_motion_cues(db, project_id, timeline)
            incoming = {track.id: track for track in timeline.tracks}
            if restore is None:
                old_transforms = (current.composition or {}).get("transforms", {})
                new_transforms = (timeline.composition or {}).get("transforms", {})
                for track in current.tracks:
                    if track.locked:
                        edited = incoming.get(track.id)
                        if edited is None or edited.model_copy(update={"locked": True}) != track:
                            raise Conflict(f"Unlock {track.name} before editing its contents")
                        if any(old_transforms.get(clip.id) != new_transforms.get(clip.id) for clip in track.clips):
                            raise Conflict(f"Unlock {track.name} before changing its composition transforms")
                if current.composition or timeline.composition:
                    from sutramotion.services.ai_editor.objects import protect_locked

                    protect_locked(current, timeline)
            updated = now()
            db.execute("INSERT INTO editor_revisions VALUES(?,?,?,?,?,?,?)",
                       (project_id, expected + 1, timeline.model_dump_json(), label, actor["id"], updated, restore))
            db.execute("UPDATE editor_projects SET revision=?,updated_at=? WHERE id=?", (expected + 1, updated, project_id))
            if skill_job:
                db.execute("INSERT INTO editor_skill_decisions VALUES(?,?,?,?,?,?,?)",
                           (skill_job, project_id, actor["id"], "accepted", expected + 1, skill_note, updated))
        return self.get(project_id, actor)

    @staticmethod
    def verify_motion_cues(db, project_id: str, timeline: Timeline) -> None:
        motion = (timeline.composition or {}).get("motion") or {}
        for cue in motion.get("cues", []):
            if cue["provenance"] != "measured":
                continue
            kind = "editor_beats" if cue["kind"] == "beat" else "editor_transcribe"
            row = db.execute(
                "SELECT jobs.payload, editor_job_results.document FROM jobs JOIN editor_job_results "
                "ON editor_job_results.job_id=jobs.id WHERE jobs.id=? AND jobs.project_id=? "
                "AND jobs.kind=? AND jobs.state='completed'", (cue["job_id"], project_id, kind),
            ).fetchone()
            if not row or json.loads(row[0]).get("asset_id") != cue["asset_id"]:
                raise ValueError("Measured cue requires a completed result from this project's source")
            result = json.loads(row[1])
            if cue["kind"] == "beat":
                match = any(event["time_ms"] == cue["source_ms"] for event in result.get("onsets", []))
            else:
                match = any(word["start_ms"] == cue["source_ms"] and word["text"].strip() == cue["label"].strip()
                            for segment in result.get("cues", []) for word in segment.get("words", []))
            if not match:
                raise ValueError("Measured cue does not match an onset or word timestamp in the verified result")

    @staticmethod
    def expect(project: dict, expected: int) -> None:
        if expected != project["revision"]:
            raise Conflict(f"Project changed. Current revision is {project['revision']}")

    def upload(self, project_id: str, actor: dict, name: str, size: int, license_note: str) -> dict:
        extension = Path(name).suffix.lower()
        if extension not in media.FORMATS or len(name) > 200 or any(c in name for c in "/\\\r\n\x00"):
            raise ValueError("Choose a supported local media file")
        quota = int(os.environ.get("SUTRAMOTION_EDITOR_QUOTA_BYTES", str(50 * 1024**3)))
        file_limit = int(os.environ.get("SUTRAMOTION_EDITOR_MAX_FILE_BYTES", str(12 * 1024**3)))
        if size < 1 or size > min(file_limit, quota):
            raise ValueError(f"Upload must be between 1 and {min(file_limit, quota)} bytes")
        upload_id = uuid4().hex
        with closing(self.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self.project(db, project_id, actor)
            reserved = db.execute("SELECT coalesce(sum(bytes-received),0) FROM editor_uploads").fetchone()[0]
            total = db.execute("SELECT (SELECT coalesce(sum(bytes),0) FROM editor_uploads AS upload "
                               "WHERE NOT EXISTS(SELECT 1 FROM editor_job_results WHERE job_id=upload.job_id)) + "
                               "(SELECT coalesce(sum(bytes),0) FROM editor_assets)").fetchone()[0]
            if size + total > quota or size + reserved + 64 * 1024**2 > shutil.disk_usage(self.directory).free:
                raise Conflict("Editor storage quota or available disk space would be exceeded")
            db.execute("INSERT INTO editor_uploads(id,project_id,name,extension,bytes,license,created_at) VALUES(?,?,?,?,?,?,?)",
                       (upload_id, project_id, name, extension, size, license_note, now()))
        return {"id": upload_id, "received": 0, "size": size}

    def upload_row(self, db, project_id: str, upload_id: str) -> dict:
        row = db.execute("SELECT * FROM editor_uploads WHERE id=? AND project_id=?", (upload_id, project_id)).fetchone()
        if row is None:
            raise LookupError("Editor upload not found")
        return dict(row)

    def upload_status(self, project_id: str, actor: dict, upload_id: str) -> dict:
        with closing(self.queue.connect()) as db:
            self.project(db, project_id, actor)
            row = self.upload_row(db, project_id, upload_id)
            return {"id": upload_id, "received": row["received"], "size": row["bytes"], "job_id": row["job_id"]}

    def chunk(self, project_id: str, actor: dict, upload_id: str, offset: int, content: bytes) -> dict:
        if not 0 < len(content) <= CHUNK_BYTES:
            raise ValueError("Send a chunk of up to 8 MiB")
        self.upload_status(project_id, actor, upload_id)
        with file_lock(self.path(f"upload-{upload_id}.lock")), closing(self.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = self.upload_row(db, project_id, upload_id)
            current = row["received"]
            if row["job_id"] or offset != current or offset + len(content) > row["bytes"]:
                raise Conflict(f"Upload offset is {current} out of {row['bytes']} bytes")
            path = self.path(f"upload-{upload_id}{row['extension']}")
            with path.open("r+b" if path.exists() else "xb") as stream:
                stream.seek(0, 2)
                if stream.tell() < current:
                    raise Conflict("Upload data is missing from local storage")
                stream.truncate(current)
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            received = offset + len(content)
            db.execute("UPDATE editor_uploads SET received=? WHERE id=?", (received, upload_id))
        return {"id": upload_id, "received": received, "size": row["bytes"]}

    def finish_upload(self, project_id: str, actor: dict, upload_id: str) -> dict:
        with closing(self.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            project = self.project(db, project_id, actor)
            row = self.upload_row(db, project_id, upload_id)
            if row["received"] != row["bytes"]:
                raise Conflict("Resume the upload before queuing inspection")
            job_id = row["job_id"]
            if job_id is None:
                payload = {"upload_id": upload_id, "revision": project["revision"]}
                job_id = self.queue.enqueue(project_id, [], payload, kind="editor_ingest", transaction=db)
                db.execute("UPDATE editor_uploads SET job_id=? WHERE id=?", (job_id, upload_id))
        return self.job(project_id, actor, job_id)

    def discard_upload(self, project_id: str, actor: dict, upload_id: str) -> None:
        self.upload_status(project_id, actor, upload_id)
        with file_lock(self.path(f"upload-{upload_id}.lock")), closing(self.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = self.upload_row(db, project_id, upload_id)
            if row["job_id"]:
                job = db.execute("SELECT state FROM jobs WHERE id=?", (row["job_id"],)).fetchone()
                if job is None or job["state"] not in {"cancelled", "failed", "quarantined"}:
                    raise Conflict("Finish or cancel active processing before discarding an unfinished upload")
                if db.execute("SELECT 1 FROM editor_job_results WHERE job_id=?", (row["job_id"],)).fetchone():
                    raise Conflict("The uploaded original has already been processed")
            db.execute("DELETE FROM editor_uploads WHERE id=?", (upload_id,))
            self.path(f"upload-{upload_id}{row['extension']}").unlink(missing_ok=True)

    def asset_path(self, asset: dict) -> Path:
        return self.path(f"asset-{asset['id']}{asset['extension']}")

    def export_budget(self, output: Path) -> int:
        quota = int(os.environ.get("SUTRAMOTION_EDITOR_EXPORT_QUOTA_BYTES", str(32 * 1024**3)))
        used = sum(path.stat().st_size for path in self.directory.glob("job-*")
                   if path.is_file() and not path.is_symlink() and path != output)
        free = shutil.disk_usage(self.directory).free - 64 * 1024**2
        budget = min(quota - used, free, 12 * 1024**3)
        if budget < 32 * 1024**2:
            raise ValueError("Editor export quota or available disk space would be exceeded")
        return budget

    def add_derived(self, project_id: str, job_id: str, output: Path, original: dict, treatment: dict) -> str:
        """Register a job-owned derived copy while retaining the original asset and its rights."""
        target = self.path(f"asset-{job_id}.mp4")
        metadata = media.inspect(output)
        digest = media.sha256(output)
        size = output.stat().st_size
        thumbnail_path = self.path(f"thumbnail-{job_id}.jpg")
        metadata.update(derived_from=original["id"], stabilization=treatment,
                        thumbnail=media.thumbnail(output, thumbnail_path, metadata))
        quota = int(os.environ.get("SUTRAMOTION_EDITOR_QUOTA_BYTES", str(50 * 1024**3)))
        source_limit = int(os.environ.get("SUTRAMOTION_EDITOR_MAX_FILE_BYTES", str(12 * 1024**3)))
        with closing(self.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            duplicate = db.execute("SELECT id FROM editor_assets WHERE project_id=? AND sha256=?", (project_id, digest)).fetchone()
            if duplicate:
                thumbnail_path.unlink(missing_ok=True)
                return duplicate["id"]
            used = db.execute("SELECT (SELECT coalesce(sum(bytes),0) FROM editor_assets) + "
                              "(SELECT coalesce(sum(bytes),0) FROM editor_uploads WHERE NOT EXISTS("
                              "SELECT 1 FROM editor_job_results WHERE job_id=editor_uploads.job_id))").fetchone()[0]
            if size > source_limit or used + size > quota:
                raise Conflict("The stabilized copy would exceed the project media quota")
            checkpoint()
            output.replace(target)
            name = f"{Path(original['name']).stem[:175]} (stabilized).mp4"
            db.execute("INSERT INTO editor_assets VALUES(?,?,?,?,?,?,?,?,?)",
                       (job_id, project_id, name, ".mp4", size, digest, original["license"], json.dumps(metadata), now()))
        return job_id

    def ingest(self, project_id: str, upload_id: str) -> dict:
        with closing(self.queue.connect()) as db:
            row = self.upload_row(db, project_id, upload_id)
        target = self.asset_path(row)
        source = self.path(f"upload-{upload_id}{row['extension']}")
        path = source if source.is_file() else target
        if not path.is_file() or path.stat().st_size != row["bytes"]:
            raise ValueError("Upload data is missing or incomplete")
        metadata = media.inspect(path)
        digest = media.sha256(path)
        with closing(self.queue.connect()) as db:
            duplicate = db.execute("SELECT id FROM editor_assets WHERE project_id=? AND sha256=?", (project_id, digest)).fetchone()
        if duplicate is None:
            metadata["thumbnail"] = media.thumbnail(path, self.path(f"thumbnail-{upload_id}.jpg"), metadata)
        checkpoint()
        with closing(self.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT id FROM editor_assets WHERE project_id=? AND sha256=?", (project_id, digest)).fetchone()
            if existing is None:
                if path != target:
                    path.replace(target)
                db.execute("INSERT INTO editor_assets VALUES(?,?,?,?,?,?,?,?,?)",
                           (upload_id, project_id, row["name"], row["extension"], row["bytes"], digest,
                            row["license"], json.dumps(metadata), now()))
            asset_id = existing["id"] if existing else upload_id
        return {"asset_id": asset_id, "duplicate": asset_id != upload_id, "sha256": digest}

    def enqueue(self, project_id: str, actor: dict, kind: str, expected: int, options: dict) -> dict:
        job_kind = "editor_" + kind
        if job_kind not in EDITOR_JOB_KINDS or kind == "ingest":
            raise ValueError("Unknown editor job type")
        hyperframes = options.get("backend") == "hyperframes"
        if hyperframes:
            from sutramotion.services.ai_editor.hyperframes.runtime import (
                require_runtime,
            )

            if kind not in {"preview", "render"} or options.get("encoder", "cpu") != "cpu":
                raise ValueError("HyperFrames supports CPU preview and export jobs")
        elif "composition" in options:
            raise ValueError("Composition extensions require the HyperFrames backend")
        with closing(self.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            project = self.project(db, project_id, actor)
            self.expect(project, expected)
            timeline = self.timeline(db, project_id, expected)
            assets = self.assets(db, project_id)
            asset_id = options.get("asset_id")
            if kind == "object_plan":
                from sutramotion.services.ai_editor.objects import (
                    ObjectRequest,
                    inspect,
                )

                request = ObjectRequest.model_validate(options["request"])
                inspect(timeline, request.scope, request.feedback, assets)
                if any(assets.get(key, {}).get("kind") != "image" for key in request.image_ids):
                    raise ValueError("The image shelf must contain project-owned still images")
            if kind in {"transcribe", "beats"} and asset_id not in assets:
                raise ValueError("Select a valid project asset")
            if kind == "stabilize" and assets.get(asset_id, {}).get("kind") != "video":
                raise ValueError("Select a video asset to stabilize")
            if kind == "proxy":
                from sutramotion.services.ai_editor.proxies import SIZES

                if assets.get(asset_id, {}).get("kind") != "video" or options.get("proxy_size") not in SIZES:
                    raise ValueError("Select a project video and a supported proxy resolution")
            elif options.get("proxy_size") is not None:
                raise ValueError("Proxy resolution requires a proxy job")
            source_job = options.get("source_job_id")
            if kind == "review":
                source = db.execute("SELECT payload,kind,state FROM jobs WHERE id=? AND project_id=?",
                                    (source_job, project_id)).fetchone()
                if not source or source["kind"] != "editor_render" or source["state"] != "completed":
                    raise ValueError("Select a completed final render from this editor project")
                snapshot = json.loads(source["payload"])
                if snapshot["revision"] != expected:
                    raise Conflict("Render the current revision before requesting a repair draft")
                if options.get("repair_gaps") and snapshot.get("backend", "ffmpeg") != "ffmpeg":
                    raise ValueError("Render the baseline with FFmpeg before requesting a repair draft")
            elif source_job is not None or options.get("repair_gaps"):
                raise ValueError("Baseline export and repair settings require a review job")
            video_ids = list(dict.fromkeys([*([asset_id] if asset_id else []), *options.get("asset_ids", [])]))
            if kind in {"analyze", "plan"}:
                if len(video_ids) > 4:
                    raise ValueError("Choose up to four video sources")
                if any(assets.get(key, {}).get("kind") != "video" for key in video_ids):
                    raise ValueError("Visual analysis requires video assets from this project")
                if not video_ids and (kind == "analyze" or options.get("mode") != "model"):
                    raise ValueError("Select one or more project videos")
            source_ranges = options.get("source_ranges", {})
            if source_ranges:
                if (kind not in {"analyze", "plan"} or options.get("mode") == "model"
                        or set(source_ranges) - set(video_ids)):
                    raise ValueError("Select the corresponding flight sources and use motion rules for keep and reject ranges")
                pinned = 0
                for key, ranges in source_ranges.items():
                    for items in ranges.values():
                        previous = 0
                        for left, right in sorted(items):
                            if left < previous or right - left < 50 or right > assets[key]["duration_ms"]:
                                raise ValueError("Flight ranges must be nonoverlapping, at least 50 ms and inside their source")
                            previous = right
                    pinned += sum(end - start for start, end in ranges["must_keep"])
                    if any(left < end and right > start for start, end in ranges["must_keep"] for left, right in ranges["reject"]):
                        raise ValueError("Keep and reject ranges cannot overlap")
                if pinned > options.get("target_ms", 30_000):
                    raise ValueError("Kept ranges exceed the output duration budget")
            music_id = options.get("music_asset_id")
            if music_id is not None and (kind != "plan" or options.get("mode") not in {"rules", "model"}
                                         or timeline.duration_ms or assets.get(music_id, {}).get("kind") != "audio"):
                raise ValueError("Choose an imported audio source for a new highlight plan on a blank timeline")
            if options.get("plan_profile") is not None:
                from sutramotion.services.ai_editor.timeline import Profile

                if kind != "plan" or timeline.duration_ms:
                    raise ValueError("A plan output profile requires a blank timeline")
                Profile.model_validate(options["plan_profile"])
            if options.get("planner_model") is not None and (kind != "plan" or options.get("mode") != "model"):
                raise ValueError("A planner model requires a local-model edit plan")
            if options.get("encoder") == "vaapi" and (kind != "render" or options.get("backend") != "ffmpeg"):
                raise ValueError("VAAPI is available for final FFmpeg renders")
            if options.get("gpu_lane", "auto") != "auto" and options.get("encoder") != "vaapi":
                raise ValueError("Select VAAPI before selecting a GPU assignment")
            if kind == "beats" and not assets[asset_id]["has_audio"]:
                raise ValueError("Beat analysis requires a source with audio")
            if kind in {"preview", "render", "interchange"} and timeline.duration_ms == 0:
                raise ValueError("Add a clip to the timeline before exporting")
            if kind.startswith("preview") and (options.get("end_ms") is not None or options.get("start_ms") is not None):
                left, right = options.get("start_ms"), options.get("end_ms")
                if left is None or right is None or not 0 <= left < right <= timeline.duration_ms:
                    raise ValueError("Preview range must fit inside the saved timeline")
            if hyperframes:
                from sutramotion.services.ai_editor.hyperframes.composition import (
                    Extension,
                    compile_project,
                )

                extension = Extension.model_validate(options.get("composition", timeline.composition or {}))
                if timeline.composition is not None and extension != Extension.model_validate(timeline.composition):
                    raise ValueError("Save composition changes as a new revision before rendering")
                compile_project(timeline, assets, extension, project_id=project_id, revision=expected,
                                preview=kind == "preview", start_ms=options.get("start_ms"),
                                end_ms=options.get("end_ms"), max_bytes=32 * 1024**2)
                runtime = require_runtime(self.root)
                options = {**options, "composition": extension.model_dump(mode="json"),
                           "renderer_image": runtime["image"]}
            elif kind in {"render", "preview"} and timeline.composition:
                from sutramotion.services.ai_editor.hyperframes.composition import (
                    Extension,
                )

                if Extension.model_validate(timeline.composition) != Extension():
                    raise ValueError("Select HyperFrames to render this revision's composition graphics and styles")
            job_id = self.queue.enqueue(project_id, [], {**options, "revision": expected}, kind=job_kind, transaction=db)
        return self.job(project_id, actor, job_id)

    def apply_review(self, project_id: str, actor: dict, job_id: str, expected: int) -> dict:
        item = self.job(project_id, actor, job_id)
        review = item["result"] or {}
        if item["kind"] != "review" or review.get("state") != "repair_ready":
            raise Conflict("The review has no verified repair draft")
        if item["revision"] != expected:
            raise Conflict("The repair draft belongs to a different revision")
        artifact = self.path(f"job-{job_id}.mp4")
        if not artifact.is_file() or media.sha256(artifact) != review["candidate_manifest"]["sha256"]:
            raise Conflict("The repaired output has changed. Run the review again.")
        return self.save(project_id, actor, expected, Timeline.model_validate(review["draft_timeline"]), "Applied verified repair")

    def jobs(self, project_id: str, actor: dict) -> list[dict]:
        with closing(self.queue.connect()) as db:
            self.project(db, project_id, actor)
            return [self.job_summary(db, row) for row in db.execute("SELECT * FROM jobs WHERE project_id=? "
                    "AND kind GLOB 'editor_*' ORDER BY created_at DESC LIMIT 40", (project_id,))]

    def job(self, project_id: str, actor: dict, job_id: str) -> dict:
        with closing(self.queue.connect()) as db:
            self.project(db, project_id, actor)
            row = db.execute("SELECT * FROM jobs WHERE id=? AND project_id=? AND kind GLOB 'editor_*'",
                             (job_id, project_id)).fetchone()
            if row is None:
                raise LookupError("Editor job not found")
            return self.job_summary(db, row)

    def job_summary(self, db, row) -> dict:
        result = db.execute("SELECT document FROM editor_job_results WHERE job_id=?", (row["id"],)).fetchone()
        nodes = [dict(node) for node in db.execute("SELECT node,state,progress FROM job_nodes WHERE job_id=? ORDER BY rowid",
                                                   (row["id"],))]
        payload = json.loads(row["payload"])
        return {"id": row["id"], "kind": row["kind"].removeprefix("editor_"), "state": row["state"],
                "revision": payload["revision"], "created_at": row["created_at"], "error": row["error"],
                "asset_id": payload.get("asset_id"), "asset_ids": payload.get("asset_ids", []), "nodes": nodes,
                "result": json.loads(result[0]) if result and row["state"] == "completed" else None}

    def retry(self, project_id: str, actor: dict, job_id: str) -> dict:
        previous = self.job(project_id, actor, job_id)
        with closing(self.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if old["state"] not in {"failed", "cancelled", "interrupted", "quarantined"}:
                raise Conflict("Only stopped editor jobs can be retried")
            payload = json.loads(old["payload"])
            if previous["kind"] == "ingest" and self.upload_row(db, project_id, payload["upload_id"])["job_id"] != job_id:
                raise Conflict("This upload already has another inspection job")
            retry_id = self.queue.enqueue(project_id, [], payload, kind=old["kind"], transaction=db)
            if previous["kind"] == "ingest":
                db.execute("UPDATE editor_uploads SET job_id=? WHERE id=?", (retry_id, payload["upload_id"]))
        return self.job(project_id, actor, retry_id)

    def result(self, job_id: str) -> dict | None:
        with closing(self.queue.connect()) as db:
            row = db.execute("SELECT document FROM editor_job_results WHERE job_id=?", (job_id,)).fetchone()
            return json.loads(row[0]) if row else None

    def complete(self, job_id: str, result: dict) -> bool:
        with closing(self.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT state FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None or row["state"] != "running":
                return False
            db.execute("INSERT OR REPLACE INTO editor_job_results VALUES(?,?,?)", (job_id, json.dumps(result), now()))
            return True

    def cleanup_ingest(self, project_id: str, upload_id: str) -> None:
        with closing(self.queue.connect()) as db:
            row = self.upload_row(db, project_id, upload_id)
        self.path(f"upload-{upload_id}{row['extension']}").unlink(missing_ok=True)
