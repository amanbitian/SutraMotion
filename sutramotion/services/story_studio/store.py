from __future__ import annotations

import json
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from sutramotion.compile.privacy import scan
from sutramotion.engine.hashing import stable_hash
from sutramotion.jobs.queue import JobQueue
from sutramotion.services.story_studio.contracts import (
    Channel,
    Character,
    Episode,
    Schedule,
)

STOPPED = ("failed", "cancelled", "interrupted", "quarantined")


class Conflict(ValueError):
    pass


def now() -> str:
    return datetime.now(UTC).isoformat()


def dump(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def requirements(channel: Channel, brief: str = "", topic: str = "") -> list[dict]:
    items = [
        ("duration", f"Duration {channel.min_seconds}–{channel.max_seconds} seconds", "media"),
        ("format", f"Output format {channel.format}", "media"),
        ("structure", " → ".join(channel.beats), "script"),
        ("cast", "Use the saved cast: " + ", ".join(channel.cast), "script"),
        ("evidence", "Use approved wording for factual claims", "script"),
        ("originality", "Use a new title and dialogue", "script"),
        ("editorial", f"Fit {channel.niche}, {channel.audience}, and the {channel.tone} tone", "critic"),
        ("arc", "Each scene's action and dialogue fulfill its assigned story beat", "critic"),
        ("factuality", "Keep fiction distinct and support all educational claims", "critic"),
    ]
    if channel.verify_speech:
        items.append(("speech", "Validate measured speech against approved dialogue", "media"))
    if channel.review_visuals:
        items.append(("visual", f"All scenes pass visual review at {channel.minimum_visual_score}/100", "media"))
    if topic:
        items.append(("topic", topic, "critic"))
    if brief:
        items.append(("brief", brief, "critic"))
    compiled = [{"id": key, "instruction": text, "validator": validator, "mandatory": True}
                for key, text, validator in items]
    compiled.extend({"id": f"R{index:03}", "validator": "critic", **rule.model_dump()}
                    for index, rule in enumerate(channel.rules, 1))
    for prefix, label, phrases in (("I", "Include", channel.required_phrases), ("X", "Exclude", channel.forbidden_phrases)):
        compiled.extend({"id": f"{prefix}{index:03}", "validator": "script", "mandatory": True,
                         "instruction": f"{label} the dialogue phrase “{text}”"}
                        for index, text in enumerate(phrases, 1))
    return compiled


class Store:
    def __init__(self, root: Path, queue: JobQueue):
        self.root = root
        self.queue = queue

    @contextmanager
    def transaction(self):
        with closing(self.queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def profile(db, kind, key, version=None):
        row = db.execute(
            "SELECT version, document, author_id, created_at FROM studio_profiles "
            "WHERE kind=? AND id=? AND (? IS NULL OR version=?) ORDER BY version DESC LIMIT 1",
            (kind, key, version, version),
        ).fetchone()
        if row is None:
            raise LookupError(f"{kind.capitalize()} {key} was not found")
        return {**json.loads(row["document"]), "version": row["version"],
                "author_id": row["author_id"], "created_at": row["created_at"]}

    def profiles(self, kind: str) -> list[dict]:
        with closing(self.queue.connect()) as db:
            rows = db.execute("SELECT id, version FROM studio_profiles WHERE kind=? ORDER BY id, version DESC", (kind,))
            return [self.profile(db, kind, row["id"], row["version"]) for row in rows]

    def inspect_channel(self, profile: Channel) -> list[dict]:
        with closing(self.queue.connect()) as db:
            for key in profile.cast:
                self.profile(db, "character", key)
        return requirements(profile)

    def save_profile(self, profile: Channel | Character, author: int, base_version: int) -> dict:
        data = profile.model_dump(mode="json")
        kind = "channel" if isinstance(profile, Channel) else "character"
        # Keep citation URLs as metadata. Models and exports receive only the allowed fields.
        prose = profile.model_dump(exclude={"evidence"}) if isinstance(profile, Channel) else data
        if isinstance(profile, Channel):
            prose["evidence"] = [item.model_dump(exclude={"url"}) for item in profile.evidence]
        if scan(dump(prose), root=self.root, allow_percentages=True):
            raise ValueError("Remove links or private information from profile text")
        with self.transaction() as db:
            if isinstance(profile, Channel):
                for key in profile.cast:
                    self.profile(db, "character", key)
            current = db.execute("SELECT MAX(version) FROM studio_profiles WHERE kind=? AND id=?",
                                 (kind, profile.id)).fetchone()[0] or 0
            if current != base_version:
                raise Conflict("The profile has a newer version. Reload it before saving.")
            db.execute("INSERT INTO studio_profiles VALUES(?,?,?,?,?,?)",
                       (kind, profile.id, current + 1, dump(data), author, now()))
            return self.profile(db, kind, profile.id)

    def enqueue(self, request: Episode, author: int, key: str | None, db=None) -> list[dict]:
        if db is None:
            with self.transaction() as connection:
                return self.enqueue(request, author, key, connection)
        checksum = stable_hash(request.model_dump(mode="json"))
        if scan(request.topic + "\n" + request.brief, root=self.root, allow_percentages=True):
            raise ValueError("Remove links or private information from the episode brief")
        if key is not None:
            previous = db.execute("SELECT id,request_hash FROM studio_episodes "
                                  "WHERE author_id=? AND request_key=? ORDER BY batch_position",
                                  (author, key)).fetchall()
            if previous:
                if previous[0]["request_hash"] != checksum:
                    raise Conflict("This idempotency key belongs to a different episode request")
                return [self.episode(row["id"], db) for row in previous]
        channel = self.profile(db, "channel", request.channel_id, request.channel_version)
        cast = [self.profile(db, "character", slug) for slug in channel["cast"]]
        snapshot = {"channel": channel, "cast": cast, "topic": request.topic, "brief": request.brief}
        result = []
        for index in range(request.count):
            episode_id = uuid4().hex
            job_id = self.queue.enqueue(episode_id, [channel["format"]], kind="story_episode", transaction=db)
            db.execute("INSERT INTO studio_episodes VALUES(?,?,?,?,?,?,?,?)",
                       (episode_id, job_id, author, key, checksum, index, dump(snapshot), now()))
            result.append(self.episode(episode_id, db))
        return result

    def schedule(self, author: int, spec: Schedule) -> dict:
        request = Episode(channel_id=spec.channel_id, channel_version=spec.channel_version, brief=spec.brief)
        if scan(request.brief, root=self.root, allow_percentages=True):
            raise ValueError("Remove links or private information from the schedule")
        schedule_id = uuid4().hex
        next_at = (datetime.now(UTC) + timedelta(minutes=spec.interval_minutes)).isoformat()
        with self.transaction() as db:
            channel = self.profile(db, "channel", request.channel_id, request.channel_version)
            enabled = db.execute("SELECT 1 FROM studio_schedules WHERE stopped=0 AND remaining>0 "
                                 "AND json_extract(request,'$.channel_id')=?", (request.channel_id,)).fetchone()
            if enabled:
                raise Conflict("This channel already has an active schedule")
            db.execute("INSERT INTO studio_schedules(id,author_id,request,interval_minutes,remaining,next_at) VALUES(?,?,?,?,?,?)",
                       (schedule_id, author, request.model_dump_json(), spec.interval_minutes, spec.episode_limit, next_at))
            return {"id": schedule_id, "channel": channel["name"], "next_at": next_at}

    def schedules(self) -> list[dict]:
        with closing(self.queue.connect()) as db:
            rows = db.execute("SELECT id,request,interval_minutes,remaining,next_at,last_episode,stopped "
                              "FROM studio_schedules ORDER BY next_at DESC LIMIT 100").fetchall()
            return [{**dict(row), "request": json.loads(row["request"])} for row in rows]

    def stop_schedule(self, schedule_id: str) -> bool:
        with closing(self.queue.connect()) as db:
            return db.execute("UPDATE studio_schedules SET stopped=1 WHERE id=? AND stopped=0 AND remaining>0",
                              (schedule_id,)).rowcount == 1

    def schedule_due(self):
        current = datetime.now(UTC)
        with self.transaction() as db:
            due = db.execute(
                "SELECT s.* FROM studio_schedules s LEFT JOIN studio_episodes e ON e.id=s.last_episode "
                "LEFT JOIN jobs j ON j.id=e.job_id "
                "WHERE s.stopped=0 AND s.remaining>0 AND s.next_at<=? "
                "AND (j.state IS NULL OR j.state NOT IN ('queued','running')) ORDER BY s.next_at LIMIT 1",
                (current.isoformat(),),
            ).fetchone()
            if not due:
                return None
            request = Episode.model_validate_json(due["request"])
            episode = self.enqueue(request, due["author_id"], None, db)[0]
            next_at = (current + timedelta(minutes=due["interval_minutes"])).isoformat()
            db.execute("UPDATE studio_schedules SET next_at=?,remaining=remaining-1,last_episode=? WHERE id=?",
                       (next_at, episode["id"], due["id"]))
            return episode

    def episode(self, episode_id: str, db=None) -> dict:
        if db is None:
            with closing(self.queue.connect()) as conn:
                return self.episode(episode_id, conn)
        row = db.execute(
            "SELECT e.id,e.snapshot,e.job_id,e.created_at,j.state,j.error,j.started_at,j.finished_at "
            "FROM studio_episodes e JOIN jobs j ON e.job_id=j.id WHERE e.id=?", (episode_id,),
        ).fetchone()
        if row is None:
            raise LookupError("Episode was not found")
        return {**dict(row), "snapshot": json.loads(row["snapshot"])}

    def list_episodes(self) -> list[dict]:
        with closing(self.queue.connect()) as db:
            items = db.execute("SELECT id FROM studio_episodes ORDER BY created_at DESC LIMIT 100").fetchall()
            return [self.episode(row["id"], db) for row in items]

    def counts(self) -> dict[str, int]:
        with closing(self.queue.connect()) as db:
            return dict(db.execute("SELECT j.state, COUNT(*) FROM studio_episodes e JOIN jobs j ON e.job_id = j.id "
                                   "GROUP BY j.state").fetchall())

    def retry(self, episode_id: str, *, expected_job: str | None = None) -> dict:
        with self.transaction() as db:
            episode = self.episode(episode_id, db)
            if episode["state"] not in STOPPED or (expected_job and expected_job != episode["job_id"]):
                raise Conflict("Only the current stopped episode can be retried")
            job_id = self.queue.enqueue(episode_id, [episode["snapshot"]["channel"]["format"]],
                                        kind="story_episode", transaction=db)
            db.execute("UPDATE studio_episodes SET job_id=? WHERE id=?", (job_id, episode_id))
            if episode["state"] == "quarantined":
                preserve_concepts = episode["error"] != "No distinct topic was proposed"
                db.execute("DELETE FROM studio_checkpoints WHERE episode_id=? AND "
                           "(stage LIKE 'attempt:%' OR stage IN ('script', 'delivery', 'technical') OR (?=0 AND stage='concepts'))",
                           (episode_id, preserve_concepts))
            return self.episode(episode_id, db)

    def get(self, episode_id: str, stage: str):
        with closing(self.queue.connect()) as db:
            row = db.execute("SELECT document FROM studio_checkpoints WHERE episode_id=? AND stage=?",
                             (episode_id, stage)).fetchone()
            return json.loads(row["document"]) if row else None

    def put(self, episode_id: str, stage: str, data):
        with closing(self.queue.connect()) as db:
            db.execute("INSERT INTO studio_checkpoints VALUES(?,?,?,?) ON CONFLICT(episode_id, stage) "
                       "DO UPDATE SET document=excluded.document,updated_at=excluded.updated_at",
                       (episode_id, stage, dump(data), now()))

    def return_script(self, episode_id: str, script: dict, reason: str):
        with self.transaction() as db:
            revision = {**script, "accepted": False, "error": reason}
            db.execute("UPDATE studio_checkpoints SET document=?,updated_at=? WHERE episode_id=? AND stage=?",
                       (dump(revision), now(), episode_id, f"attempt:{script['attempt']}"))
            db.execute("DELETE FROM studio_checkpoints WHERE episode_id=? AND stage='script'", (episode_id,))

    def history(self, episode_id: str, channel_id: str) -> list[dict]:
        with closing(self.queue.connect()) as db:
            rows = db.execute("SELECT c.document FROM studio_checkpoints c JOIN studio_episodes e ON e.id=c.episode_id "
                              "WHERE stage='script' AND e.id<>? AND json_extract(e.snapshot,'$.channel.id')=? "
                              "ORDER BY c.updated_at DESC LIMIT 100", (episode_id, channel_id))
            return [json.loads(row["document"])["script"] for row in rows]

    def directory(self, episode_id: str) -> Path:
        from re import fullmatch

        if not fullmatch(r"[a-f0-9]{32}", episode_id):
            raise LookupError("Episode was not found")
        base = (self.root / "data" / "story-studio").resolve()
        folder = (base / episode_id).resolve()
        if folder.parent != base or folder.name != episode_id:
            raise LookupError("Episode folder was not found")
        return folder
