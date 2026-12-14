"""Local executable skill, draft and editorial preference endpoints."""
from __future__ import annotations

import json
import re
from contextlib import closing
from typing import Literal

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse
from pydantic import Field

from sutramotion.api.routes.ai_editor import (
    CSRF,
    PRODUCER,
    STORE,
    Expected,
    request_errors,
)
from sutramotion.services.ai_editor import skill_store
from sutramotion.services.ai_editor.jobs import capabilities
from sutramotion.services.ai_editor.live import projection
from sutramotion.services.ai_editor.skill_contracts import (
    Builder,
    Preference,
    Run,
    Skill,
    SkillRef,
    builtins,
)
from sutramotion.services.ai_editor.store import Conflict, now
from sutramotion.services.ai_editor.timeline import ID, Strict, Timeline

router = APIRouter(prefix="/api/ai-editor")


class Pin(Expected):
    ref: SkillRef


class Install(Strict):
    package: str = Field(max_length=48_000)


class Lifecycle(Strict):
    ref: SkillRef
    action: Literal["approve", "enable", "disable"]


class Reviewed(Strict):
    manifest: Skill
    reviewed: Literal[True]


class Decision(Expected):
    action: Literal["accept", "reject"]
    note: str = Field(default="", max_length=360)


class Memory(Strict):
    expected_version: int = Field(default=0, ge=0, strict=True)
    action: Literal["propose", "approve", "disable", "restore"] = "propose"
    preference: Preference | None = None
    restore_version: int | None = Field(default=None, ge=1, strict=True)


@router.get("/editing-skills")
def library(actor=PRODUCER, store=STORE):
    return {"skills": skill_store.list_skills(store, actor)}


@router.post("/editing-skills/import", status_code=201)
def install(body: Install, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return skill_store.install(store, actor, body.package)


@router.post("/editing-skills/reviewed", status_code=201)
def reviewed(body: Reviewed, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return skill_store.save_reviewed(store, actor, body.manifest)


@router.post("/editing-skills/lifecycle")
def lifecycle(body: Lifecycle, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return skill_store.set_state(store, actor, body.ref, body.action)


@router.get("/editing-skills/{skill_id}/{version}/package")
def export_package(skill_id: str, version: str, actor=PRODUCER, store=STORE):
    with request_errors(), closing(store.queue.connect()) as db:
        skill, state = skill_store.resolve(db, actor["id"], SkillRef(id=skill_id, version=version), executable=False)
        if state == "quarantined":
            raise Conflict("Review the package before exporting it")
        return skill.model_dump(mode="json")


@router.get("/projects/{project_id}/skill-pin")
def get_pin(project_id: ID, actor=PRODUCER, store=STORE):
    with request_errors():
        return {"pin": skill_store.get_pin(store, project_id, actor)}


@router.post("/projects/{project_id}/skill-pin")
def pin(project_id: ID, body: Pin, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return skill_store.pin(store, project_id, actor, body.expected_revision, body.ref)


def _choose(db, actor, request, project, media_rows, *, hyperframes=None):
    pinned = db.execute("SELECT * FROM editor_skill_pins WHERE project_id=?", (project["id"],)).fetchone()
    if pinned:
        ref = SkillRef(id=pinned["skill_id"], version=pinned["version"])
        if request.ref and request.ref != ref:
            raise Conflict("Explicitly change the project's skill pin before running a different version")
        skill, _ = skill_store.resolve(db, pinned["owner_id"], ref)
        if skill_store.digest(skill) != pinned["digest"]:
            raise Conflict("The project's pinned checksum no longer matches")
        return skill, "project pin"
    if request.ref:
        return skill_store.resolve(db, actor["id"], request.ref)[0], "explicit selection"
    candidates = []
    stored = db.execute("SELECT skill_id,version FROM editor_skill_versions WHERE owner_id=? AND state='enabled'",
                        (actor["id"],))
    keys = set(builtins()) | {(row[0], row[1]) for row in stored}
    tokens = set(re.findall(r"\w+", f"{project['title']} {request.brief}".lower()))
    kinds = {item["kind"] for item in media_rows.values()} | ({"script"} if request.script else set())
    for key in sorted(keys):
        try:
            item, _ = skill_store.resolve(db, actor["id"], SkillRef(id=key[0], version=key[1]))
        except Conflict:
            continue
        if request.workflow and request.workflow not in item.workflows or kinds - set(item.media_types):
            continue
        if request.renderer and request.renderer not in item.renderers:
            continue
        if request.native_turntable and "threejs" not in item.native_adapters:
            continue
        if hyperframes is False and item.renderers == ["hyperframes"]:
            continue
        description = set(re.findall(r"\w+", f"{item.name} {item.description} {' '.join(item.workflows)}".lower()))
        preferences = skill_store.eligible_preferences(db, actor["id"], project["id"], request.channel, item.ref)
        relevance = sum(1 for preference in preferences if preference["scope"] == "skill")
        score = (len(tokens & description) * 3 + relevance, item.category == "presenter", key[0], tuple(map(int, key[1].split("."))))
        candidates.append((score, item))
    if not candidates:
        raise ValueError("No enabled skill matches the requested workflow and available renderer")
    return max(candidates, key=lambda item: item[0])[1], "local workflow and capability retrieval"


@router.post("/projects/{project_id}/skill-runs", status_code=202)
def run(project_id: ID, body: Run, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        hyperframes = None
        if body.verify_output and not body.ref:
            hyperframes = capabilities(store.root)["optional"]["hyperframes"]["available"]
        with closing(store.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            project = store.project(db, project_id, actor)
            store.expect(project, body.expected_revision)
            assets = store.assets(db, project_id)
            keys = set(body.asset_ids) | {item.asset_id for item in body.manual_cuts}
            if body.music_id:
                keys.add(body.music_id)
            if keys - assets.keys():
                raise ValueError("Skill sources must belong to the current project")
            if body.channel and not db.execute("SELECT 1 FROM motion_channels WHERE id=? AND author_id=? LIMIT 1",
                                               (body.channel, actor["id"])).fetchone():
                raise LookupError("Channel is unavailable")
            if body.specification_job:
                row = db.execute("SELECT jobs.payload,editor_job_results.document FROM jobs JOIN editor_job_results "
                                 "ON editor_job_results.job_id=jobs.id "
                                 "WHERE jobs.id=? AND jobs.project_id=? AND jobs.kind='editor_skill_builder' AND jobs.state='completed'",
                                 (body.specification_job, project_id)).fetchone()
                if not row or json.loads(row[0])["actor_id"] != actor["id"]:
                    raise LookupError("Reference specification is unavailable")
                generated = Skill.model_validate(json.loads(row[1])["manifest"])
                skill, matched = body.specification_override or generated, "reviewed reference preview"
            else:
                skill, matched = _choose(db, actor, body, project, {key: assets[key] for key in keys}, hyperframes=hyperframes)
            if body.workflow and body.workflow not in skill.workflows:
                raise ValueError("The selected skill does not support this workflow")
            if body.renderer and body.renderer not in skill.renderers:
                raise ValueError("The selected skill does not support this renderer")
            if body.use_model and "structured-json" not in skill.model_capabilities:
                raise ValueError("Skill does not support assisted model planning")
            if body.use_critic and "vision-json" not in skill.model_capabilities:
                raise ValueError("Skill does not support model-based visual review")
            if db.execute("SELECT 1 FROM jobs WHERE project_id=? AND kind='editor_skill_run' AND state IN ('queued','running')",
                          (project_id,)).fetchone():
                raise Conflict("A skill run is already active for this project")
            prefs = skill_store.eligible_preferences(db, actor["id"], project_id, body.channel, skill.ref)
            if not body.specification_job and not db.execute("SELECT 1 FROM editor_skill_pins WHERE project_id=?",
                                                            (project_id,)).fetchone():
                db.execute("INSERT OR IGNORE INTO editor_skill_pins VALUES(?,?,?,?,?,?)",
                           (project_id, actor["id"], skill.ref.id, skill.ref.version, skill_store.digest(skill), now()))
            payload = {"actor_id": actor["id"], "actor": {"id": actor["id"], "role": actor["role"]},
                       "revision": body.expected_revision, "request": body.model_dump(mode="json", exclude={"specification_override"}),
                       "skill": skill.model_dump(mode="json"), "matched": matched, "preferences": prefs}
            job_id = store.queue.enqueue(project_id, [], payload, kind="editor_skill_run", transaction=db)
        return store.job(project_id, actor, job_id)


def _draft(store, project_id, actor, job_id):
    job = store.job(project_id, actor, job_id)
    if job["kind"] != "skill_run" or job["state"] != "completed" or not job["result"]:
        raise LookupError("Completed skill draft not found")
    with closing(store.queue.connect()) as db:
        row = db.execute("SELECT payload FROM jobs WHERE id=?", (job_id,)).fetchone()
        if json.loads(row[0])["actor_id"] != actor["id"]:
            raise LookupError("Completed skill draft not found")
        decision = db.execute("SELECT action,revision,note,created_at FROM editor_skill_decisions WHERE job_id=?",
                              (job_id,)).fetchone()
    return job, dict(decision) if decision else None


@router.get("/projects/{project_id}/skill-runs/{job_id}")
def draft(project_id: ID, job_id: ID, actor=PRODUCER, store=STORE):
    with request_errors():
        job, decision = _draft(store, project_id, actor, job_id)
        return {**job, "decision": decision}


@router.get("/projects/{project_id}/skill-runs/{job_id}/live")
def preview(project_id: ID, job_id: ID, actor=PRODUCER, store=STORE):
    with request_errors():
        job, decision = _draft(store, project_id, actor, job_id)
        if decision:
            raise Conflict("This draft already has a decision")
        return projection(store, project_id, actor, job["revision"], None,
                          working=Timeline.model_validate(job["result"]["timeline"]))


@router.get("/projects/{project_id}/skill-runs/{job_id}/proof")
def proof(project_id: ID, job_id: ID, actor=PRODUCER, store=STORE):
    with request_errors():
        job, _ = _draft(store, project_id, actor, job_id)
        path = store.path(f"job-{job_id}-skill.mp4")
        if not job["result"]["proof"] or not path.is_file():
            raise LookupError("This draft has no proof export")
        return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "private, no-store"})


@router.post("/projects/{project_id}/skill-runs/{job_id}/decision")
def decision(project_id: ID, job_id: ID, body: Decision, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        job, previous = _draft(store, project_id, actor, job_id)
        if previous:
            raise Conflict("This skill draft already has a decision")
        if body.action == "accept":
            return store.save(project_id, actor, body.expected_revision, None, "Skill draft",
                              skill_job=job_id, skill_note=body.note)
        with closing(store.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute("INSERT OR IGNORE INTO editor_skill_decisions VALUES(?,?,?,?,?,?,?)",
                                (job_id, project_id, actor["id"], "rejected", job["revision"], body.note, now()))
            if not cursor.rowcount:
                raise Conflict("This skill draft already has a decision")
        return {"state": "rejected"}


@router.post("/projects/{project_id}/skill-builder", status_code=202)
def build(project_id: ID, body: Builder, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors(), closing(store.queue.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        project = store.project(db, project_id, actor)
        store.expect(project, body.expected_revision)
        skill, _ = skill_store.resolve(db, actor["id"], body.ref)
        if body.asset_id and store.assets(db, project_id).get(body.asset_id, {}).get("kind") not in {"video", "image"}:
            raise ValueError("Choose an authorized video or still from this project")
        if db.execute("SELECT 1 FROM jobs WHERE project_id=? AND kind='editor_skill_builder' AND state IN ('queued','running')",
                      (project_id,)).fetchone():
            raise Conflict("A reference study is already active")
        job_id = store.queue.enqueue(project_id, [], {"revision": body.expected_revision, "actor_id": actor["id"],
                                                     "request": body.model_dump(mode="json"),
                                                     "skill": skill.model_dump(mode="json")}, kind="editor_skill_builder",
                                     transaction=db)
        return {"id": job_id, "state": "queued", "kind": "skill_builder", "revision": body.expected_revision}


@router.get("/editorial-memory")
def memory(project_id: ID | None = None, history: bool = Query(False), actor=PRODUCER, store=STORE):
    with request_errors(), closing(store.queue.connect()) as db:
        if project_id:
            store.project(db, project_id, actor)
        decisions = []
        if project_id:
            decisions = [dict(row) for row in db.execute("SELECT job_id,action,revision,note,created_at FROM editor_skill_decisions "
                         "WHERE project_id=? AND author_id=? ORDER BY created_at DESC LIMIT 60", (project_id, actor["id"]))]
        return {"preferences": skill_store.preference_rows(db, actor["id"], history=history, project_id=project_id),
                "one_off_feedback": decisions}


@router.post("/editorial-memory", status_code=201)
def propose(body: Memory, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return skill_store.write_preference(store, actor, body.preference, expected=body.expected_version,
                                            action=body.action, restore=body.restore_version)


@router.post("/editorial-memory/{key}")
def update(key: ID, body: Memory, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return skill_store.write_preference(store, actor, body.preference, key=key, expected=body.expected_version,
                                            action=body.action, restore=body.restore_version)
