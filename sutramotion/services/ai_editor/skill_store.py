"""Skill lifecycle and scoped, versioned editorial preferences."""
from __future__ import annotations

import json
from contextlib import closing
from hashlib import sha256
from uuid import uuid4

from pydantic import ValidationError

from sutramotion.services.ai_editor.skill_contracts import (
    Preference,
    Skill,
    SkillRef,
    builtins,
)
from sutramotion.services.ai_editor.store import Conflict, Store, now


def digest(value: Skill) -> str:
    return sha256(json.dumps(value.model_dump(mode="json"), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def resolve(db, owner: int, ref: SkillRef, *, executable=True) -> tuple[Skill, str]:
    key = (ref.id, ref.version)
    builtin = builtins().get(key)
    row = db.execute("SELECT * FROM editor_skill_versions WHERE owner_id=? AND skill_id=? AND version=?",
                     (owner, *key)).fetchone()
    if row and executable and row["state"] != "enabled":
        raise Conflict("This skill version is disabled or quarantined")
    if not builtin and (not row or not row["manifest"]):
        raise LookupError("Skill version is unavailable")
    result = builtin or Skill.model_validate_json(row["manifest"])
    hashed = digest(result)
    if row and row["digest"] != hashed:
        raise Conflict("Skill checksum changed")
    return result, row["state"] if row else "enabled"


def list_skills(store: Store, actor: dict) -> list[dict]:
    owner = actor["id"]
    with closing(store.queue.connect()) as db:
        rows = {(row["skill_id"], row["version"]): dict(row) for row in db.execute(
            "SELECT * FROM editor_skill_versions WHERE owner_id=?", (owner,))}
    items = []
    for key in sorted(set(builtins()) | rows.keys()):
        row = rows.get(key, {})
        registered = builtins().get(key)
        if not registered and row.get("manifest"):
            registered = Skill.model_validate_json(row["manifest"])
        items.append({"ref": {"id": key[0], "version": key[1]}, "state": row.get("state", "enabled"),
                      "reason": row.get("reason", ""), "builtin": key in builtins(),
                      "manifest": registered.model_dump(mode="json") if registered else None})
    return items


def install(store, actor, text: str) -> dict:
    """Only validated data enters the store. Imported versions start quarantined."""
    if len(text.encode("utf-8")) > 48_000:
        raise ValueError("Skill manifests are limited to 48 KB")
    try:
        value = Skill.model_validate_json(text)
    except ValidationError:
        checksum = sha256(text.encode()).hexdigest()
        ref = SkillRef(id=f"unreviewed-{checksum[:12]}")
        body, reason = None, "Package did not match the reviewed data-only schema"
    else:
        ref, checksum = value.ref, digest(value)
        body, reason = value.model_dump_json(), "Review instructions, provenance and local dependencies before enabling"
    if (ref.id, ref.version) in builtins():
        raise Conflict("Bundled skill versions are reserved. Duplicate to a new identifier.")
    return _add_version(store, actor, ref, body, checksum, "quarantined", reason)


def _add_version(store, actor, ref, body, checksum, state, reason):
    with closing(store.queue.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        owner = actor["id"]
        previous = db.execute("SELECT digest,state FROM editor_skill_versions WHERE owner_id=? AND skill_id=? AND version=?",
                              (owner, ref.id, ref.version)).fetchone()
        if previous:
            if previous["digest"] != checksum:
                raise Conflict("That version already exists. Choose a new semantic version.")
            state = previous["state"]
        else:
            if db.execute("SELECT count(*) FROM editor_skill_versions WHERE owner_id=?", (owner,)).fetchone()[0] >= 80:
                raise Conflict("The local skill library has reached its 80-version limit")
            db.execute("INSERT INTO editor_skill_versions VALUES(?,?,?,?,?,?,?,?)",
                       (owner, ref.id, ref.version, body, checksum, state, reason, now()))
    return {"ref": ref.model_dump(), "state": state, "digest": checksum}


def save_reviewed(store, actor, value: Skill):
    if (value.ref.id, value.ref.version) in builtins():
        raise Conflict("Bundled skill versions cannot be overwritten")
    return _add_version(store, actor, value.ref, value.model_dump_json(), digest(value), "enabled", "")


def set_state(store, actor, ref, action):
    owner = actor["id"]
    with closing(store.queue.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        value, previous = resolve(db, owner, ref, executable=False)
        if action == "enable" and previous == "quarantined":
            raise Conflict("Approve the quarantined manifest before enabling it")
        if action == "approve" and previous != "quarantined":
            raise Conflict("Only a quarantined manifest needs approval")
        state = "disabled" if action == "disable" else "enabled"
        db.execute("INSERT INTO editor_skill_versions VALUES(?,?,?,?,?,?,?,?) "
                   "ON CONFLICT(owner_id,skill_id,version) DO UPDATE SET state=excluded.state,reason=excluded.reason",
                   (owner, ref.id, ref.version, value.model_dump_json(), digest(value), state, "", now()))
    return {"ref": ref.model_dump(), "state": state}


def pin(store, project_id, actor, expected, ref):
    with closing(store.queue.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        project = store.project(db, project_id, actor)
        store.expect(project, expected)
        skill, _ = resolve(db, actor["id"], ref)
        hashed = digest(skill)
        db.execute("INSERT INTO editor_skill_pins VALUES(?,?,?,?,?,?) "
                   "ON CONFLICT(project_id) DO UPDATE SET owner_id=excluded.owner_id,skill_id=excluded.skill_id,"
                   "version=excluded.version,digest=excluded.digest,updated_at=excluded.updated_at",
                   (project_id, actor["id"], ref.id, ref.version, hashed, now()))
    return {"ref": ref.model_dump(), "digest": hashed}


def get_pin(store, project_id, actor):
    with closing(store.queue.connect()) as db:
        store.project(db, project_id, actor)
        row = db.execute("SELECT skill_id,version,digest FROM editor_skill_pins WHERE project_id=?", (project_id,)).fetchone()
        return {"ref": {"id": row["skill_id"], "version": row["version"]}, "digest": row["digest"]} if row else None


def preference_rows(db, owner, *, history=False, project_id=None):
    suffix = "" if history else ("AND version=(SELECT max(prior.version) FROM editor_preferences prior "
                                 "WHERE prior.owner_id=entry.owner_id AND prior.id=entry.id)")
    rows = db.execute(f"SELECT * FROM editor_preferences entry WHERE owner_id=? {suffix} ORDER BY created_at DESC LIMIT 1000",
                      (owner,))
    current = []
    for row in rows:
        doc = json.loads(row["document"])
        if doc.get("project_id") and doc["project_id"] != project_id:
            continue
        current.append({"id": row["id"], "version": row["version"], "state": row["state"],
                        "created_at": row["created_at"], "restored_from": row["restored_from"], **doc})
    return current


def write_preference(store, actor, value: Preference | None, *, key=None, expected=0, action="propose", restore=None):
    owner = actor["id"]
    with closing(store.queue.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("SELECT * FROM editor_preferences WHERE owner_id=? AND id=? ORDER BY version DESC LIMIT 1",
                           (owner, key)).fetchone() if key else None
        if key and not prior:
            raise LookupError("Preference not found")
        current_version = prior["version"] if prior else 0
        if current_version != expected:
            raise Conflict("Preference changed. Reload its history.")
        if not prior and action != "propose":
            raise ValueError("Propose the preference before approval")
        restored_from = None
        if action == "restore":
            row = db.execute("SELECT document,state FROM editor_preferences WHERE owner_id=? AND id=? AND version=?",
                             (owner, key, restore)).fetchone()
            if not row:
                raise LookupError("Preference version not found")
            value, state = Preference.model_validate_json(row["document"]), row["state"]
            restored_from = restore
        elif action in {"approve", "disable"}:
            if value is not None or (action == "approve" and prior["state"] != "pending"):
                raise Conflict("Approve an unchanged pending preference")
            value = Preference.model_validate_json(prior["document"])
            state = "approved" if action == "approve" else "disabled"
        else:
            state = "pending"
        if not value:
            raise ValueError("Provide preference text and scope")
        if value.project_id:
            store.project(db, value.project_id, actor)
            if value.supporting_revision is not None:
                store.timeline(db, value.project_id, value.supporting_revision)
        if value.channel and not db.execute("SELECT 1 FROM motion_channels WHERE id=? AND author_id=? LIMIT 1",
                                           (value.channel, owner)).fetchone():
            raise LookupError("Channel is unavailable")
        if value.skill:
            resolve(db, owner, value.skill, executable=False)
        count = db.execute("SELECT count(*) FROM editor_preferences WHERE owner_id=?", (owner,)).fetchone()[0]
        if count >= 1000:
            raise Conflict("The local preference history has reached its 1,000-version limit")
        key = key or uuid4().hex
        created = now()
        db.execute("INSERT INTO editor_preferences VALUES(?,?,?,?,?,?,?)",
                   (owner, key, expected + 1, value.model_dump_json(), state, created, restored_from))
    return {"id": key, "version": expected + 1, "state": state, "created_at": created, **value.model_dump(mode="json")}


def eligible_preferences(db, owner, project_id, channel, ref):
    result = []
    for row in preference_rows(db, owner, project_id=project_id):
        if row["state"] != "approved" or row["scope"] == "one-off":
            continue
        if row["scope"] == "channel" and row["channel"] != channel:
            continue
        if row["scope"] == "skill" and row["skill"] != ref.model_dump(mode="json"):
            continue
        result.append({key: row[key] for key in ("id", "version", "scope", "text", "effect")})
    weights = {"project": 0, "channel": 1, "skill": 2, "global": 3}
    return sorted(result, key=lambda value: weights[value["scope"]])[:6]
