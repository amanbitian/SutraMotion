"""Bounded programmable explainer production from a versioned topic backlog."""
from __future__ import annotations

import json
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, StringConstraints, TypeAdapter, model_validator

from sutramotion.compile.privacy import scan
from sutramotion.jobs.queue import JobQueue
from sutramotion.models.base import Strict

from .contracts import Manifest, StyleID
from .registry import resolve

Topic = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=300)]
Phrase = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Channel(Strict):
    id: StyleID
    base_version: int = Field(default=0, ge=0)
    audience: str = Field(min_length=2, max_length=200)
    instructions: str = Field(default="", max_length=800)
    required_phrases: list[Phrase] = Field(default_factory=list, max_length=8)
    forbidden_phrases: list[Phrase] = Field(default_factory=list, max_length=8)
    topics: list[Topic] = Field(min_length=1, max_length=8)
    seconds: int = Field(default=30, ge=12, le=180)
    format: Literal["youtube", "reel"] = "youtube"
    motion: Manifest

    def idea(self, topic: str) -> str:
        parts = [topic, f"Audience: {self.audience}", self.instructions]
        if self.required_phrases:
            parts.append("Include these exact narration phrases: " + ", ".join(self.required_phrases))
        if self.forbidden_phrases:
            parts.append("Omit these narration phrases: " + ", ".join(self.forbidden_phrases))
        return "\n".join(parts)

    @model_validator(mode="after")
    def validate_topic_backlog(self) -> Channel:
        from sutramotion.services.story_studio.contracts import words

        if len({topic.casefold() for topic in self.topics}) != len(self.topics):
            raise ValueError("Channel topics must be distinct")
        if not self.motion.enabled or self.motion.overrides:
            raise ValueError("A channel needs an enabled motion style and cannot pin unknown scene IDs")
        required = [" ".join(words(phrase)) for phrase in self.required_phrases]
        forbidden = [" ".join(words(phrase)) for phrase in self.forbidden_phrases]
        if "" in required or "" in forbidden:
            raise ValueError("Every narration rule needs at least one word")
        if any(f" {blocked} " in f" {needed} " for needed in required for blocked in forbidden):
            raise ValueError("A required narration phrase contains a forbidden phrase")
        if any(len(self.idea(topic)) > 2400 for topic in self.topics):
            raise ValueError("The topic, editorial direction and phrase rules must fit within 2400 characters")
        resolve(self.motion.direction, " ".join(self.topics))
        return self


class Schedule(Strict):
    channel: StyleID
    version: int = Field(ge=1)
    interval_minutes: int = Field(default=1440, ge=10, le=10080)


def save_channel(root: Path, queue: JobQueue, channel: Channel, author: int) -> dict:
    if scan(" ".join([channel.audience, channel.instructions, *channel.topics,
                       *channel.required_phrases, *channel.forbidden_phrases]), root=root, allow_percentages=True):
        raise ValueError("Remove private values and links from channel text")
    with closing(queue.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("SELECT max(version) FROM motion_channels WHERE id=?", (channel.id,)).fetchone()[0] or 0
        if channel.base_version != current:
            raise ValueError("Channel profile changed. Load the latest version first.")
        version = current + 1
        db.execute("INSERT INTO motion_channels VALUES(?,?,?,?)", (channel.id,version,channel.model_dump_json(),author))
    return {"id":channel.id,"version":version}


def schedule(queue: JobQueue, request: Schedule) -> str:
    with closing(queue.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM motion_channels WHERE id=? AND version=?",
                          (request.channel,request.version)).fetchone():
            raise ValueError("Channel version was not found")
        if db.execute("SELECT 1 FROM motion_schedules WHERE channel_id=? AND stopped=0",(request.channel,)).fetchone():
            raise ValueError("This channel already has an active schedule")
        key = uuid4().hex
        db.execute("INSERT INTO motion_schedules(id,channel_id,channel_version,next_at,interval_minutes) VALUES(?,?,?,?,?)",
                   (key,request.channel,request.version,datetime.now(UTC).isoformat(),request.interval_minutes))
    return key


def tick(queue: JobQueue, now: datetime | None = None) -> int:
    from sutramotion.services.explainers import Brief

    current = now or datetime.now(UTC)
    with closing(queue.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        due = db.execute("""SELECT s.*,c.document,j.state FROM motion_schedules s
            JOIN motion_channels c ON c.id=s.channel_id AND c.version=s.channel_version
            LEFT JOIN jobs j ON s.last_job=j.id WHERE s.stopped=0 AND s.next_at<=?
            ORDER BY s.next_at LIMIT 5""", (current.isoformat(),)).fetchall()
        queued = 0
        for row in due:
            if row["state"] in {"queued","running"}:
                continue
            channel = Channel.model_validate_json(row["document"])
            index = row["position"]
            if row["state"] in {"failed","cancelled","quarantined","interrupted"} or index >= len(channel.topics):
                db.execute("UPDATE motion_schedules SET stopped=1 WHERE id=?", (row["id"],))
                continue
            brief = Brief(idea=channel.idea(channel.topics[index]),
                          format=channel.format, seconds=channel.seconds, motion=channel.motion)
            payload = brief.model_dump(mode="json")
            payload["_motion_channel"] = {"id":row["channel_id"],"version":row["channel_version"],
                                          "schedule":row["id"],"topic_index":index}
            payload["_motion_narration_rules"] = {"required":channel.required_phrases, "forbidden":channel.forbidden_phrases}
            job = queue.enqueue(f"film_{uuid4().hex[:12]}_1",[channel.format],payload,
                                kind="explainer_create",transaction=db)
            next_at = current + timedelta(minutes=row["interval_minutes"])
            db.execute("UPDATE motion_schedules SET last_job=?,next_at=?,position=? WHERE id=?",
                       (job,next_at.isoformat(),index+1,row["id"]))
            queued += 1
        return queued


def enforce_narration(project: Path, required: list[str], forbidden: list[str]) -> None:
    from sutramotion.compile.loader import load_project
    from sutramotion.jobs.worker import JobRejected
    from sutramotion.services.story_studio.contracts import words

    if not required and not forbidden:
        return
    _, storyboard, _, _ = load_project(project)
    read = [f" {' '.join(words(segment.text))} " for scene in storyboard.scenes for segment in scene.segments]
    if any(not any(f" {' '.join(words(phrase))} " in segment for segment in read) for phrase in required):
        raise JobRejected("The draft omitted a required channel narration phrase")
    if any(any(f" {' '.join(words(phrase))} " in segment for segment in read) for phrase in forbidden):
        raise JobRejected("The draft contains a forbidden channel narration phrase")


def overview(queue: JobQueue) -> dict:
    with closing(queue.connect()) as db:
        channels = [{"id":row["id"],"version":row["version"],"profile":json.loads(row["document"])}
                    for row in db.execute("SELECT * FROM motion_channels ORDER BY id,version DESC")]
        schedules = [dict(row) for row in db.execute("SELECT * FROM motion_schedules ORDER BY next_at DESC LIMIT 100")]
    return {"channels":channels,"schedules":schedules}


def suggested_topics(root: Path, queue: JobQueue) -> list[dict]:
    """Surface reviewed workspace ideas for manual inclusion in a draft backlog."""
    with closing(queue.connect()) as db:
        rows = db.execute("""SELECT i.id,i.title,(SELECT count(*) FROM votes v WHERE v.idea_id=i.id) votes
            FROM ideas i WHERE i.status IN ('ready','shortlisted')
            ORDER BY votes DESC,i.updated_at DESC LIMIT 40""").fetchall()
    suggestions = []
    titles = set()
    topic = TypeAdapter(Topic)
    for row in rows:
        try:
            title = topic.validate_python(row["title"])
        except ValueError:
            continue
        if title.casefold() in titles or scan(title, root=root, allow_percentages=True):
            continue
        titles.add(title.casefold())
        suggestions.append({"id":row["id"], "title":title})
        if len(suggestions) == 8:
            break
    return suggestions


def stop(queue: JobQueue, schedule_id: str) -> bool:
    with closing(queue.connect()) as db:
        return bool(db.execute("UPDATE motion_schedules SET stopped=1 WHERE id=? AND stopped=0",(schedule_id,)).rowcount)
