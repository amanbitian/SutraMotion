from __future__ import annotations
import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

EDITOR_JOB_KINDS = frozenset({"editor_ingest", "editor_preview", "editor_render", "editor_analyze",
                              "editor_plan", "editor_transcribe", "editor_interchange", "editor_beats",
                              "editor_review", "editor_stabilize", "editor_proxy", "editor_object_plan",
                              "editor_skill_run", "editor_skill_builder"})


class JobQueue:
    def __init__(self, db_path: Path) -> None:
        self.db_path=db_path;db_path.parent.mkdir(parents=True,exist_ok=True)
        with closing(self.connect()) as db:db.executescript((Path(__file__).parents[1]/"db/schema.sql").read_text(encoding="utf-8"))

    def connect(self) -> sqlite3.Connection:
        db=sqlite3.connect(self.db_path,timeout=10,isolation_level=None);db.row_factory=sqlite3.Row;db.execute("PRAGMA journal_mode=WAL");db.execute("PRAGMA foreign_keys=ON");return db

    def enqueue(self, project_id: str, formats: list[str], payload: dict | None = None, priority: int = 0,
                *, kind: str = "build", transaction: sqlite3.Connection | None = None) -> str:
        if kind not in {"build", "retake", "comfy_art", "story_episode", "cinematic", "explainer_create",
                        "presenter_composition", "presenter_generate", "presenter_film", "presenter_train"} | EDITOR_JOB_KINDS:
            raise ValueError("unsupported job kind")
        if transaction is None:
            with closing(self.connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                return self.enqueue(project_id, formats, payload, priority, kind=kind, transaction=db)
        job_id=str(uuid.uuid4());now=datetime.now(timezone.utc).isoformat()
        transaction.execute("INSERT INTO jobs(id,project_id,kind,formats,class,state,priority,payload,created_at,updated_at) VALUES(?,?,?,?,'draft','queued',?,?,?,?)",(job_id,project_id,kind,json.dumps(formats),priority,json.dumps(payload or {}),now,now))
        transaction.execute("INSERT INTO events(job_id,type,payload,created_at) VALUES(?,?,?,?)",(job_id,"job.queued",json.dumps({"job_id":job_id}),now))
        return job_id

    def claim(self) -> dict | None:
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY priority DESC,created_at LIMIT 1").fetchone()
            if row is None:db.execute("COMMIT");return None
            now=datetime.now(timezone.utc).isoformat()
            db.execute("UPDATE jobs SET state='running',started_at=?,updated_at=? WHERE id=? AND state='queued'",(now,now,row["id"]))
            result=dict(row);result["state"]="running";db.execute("COMMIT");return result

    def finish(self, job_id: str, state: str, error: str | None = None) -> None:
        if state not in {"completed","failed","cancelled","interrupted","quarantined"}:raise ValueError("invalid terminal job state")
        now=datetime.now(timezone.utc).isoformat()
        with closing(self.connect()) as db:
            cur=db.execute("UPDATE jobs SET state=?,error=?,updated_at=?,finished_at=? WHERE id=? AND state='running'",(state,error,now,now,job_id))
            if cur.rowcount:
                db.execute("INSERT INTO events(job_id,type,payload,created_at) VALUES(?,?,?,?)",(job_id,"job."+state,json.dumps({"job_id":job_id,"error":error}),now))

    def pin_motion_revision(self, job_id: str, revision: str) -> str:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload FROM jobs WHERE id=? AND state='running'", (job_id,)).fetchone()
            if not row:
                raise ValueError("The explainer job is no longer running")
            payload = json.loads(row["payload"])
            pinned = payload.setdefault("_motion_revision", revision)
            db.execute("UPDATE jobs SET payload=? WHERE id=?", (json.dumps(payload), job_id))
            return pinned

    def recover_interrupted(self) -> int:
        """Requeue jobs left running by the previous single worker instance."""
        now=datetime.now(timezone.utc).isoformat()
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            rows=db.execute("SELECT id FROM jobs WHERE state='running'").fetchall()
            for row in rows:
                job_id=row["id"]
                db.execute("UPDATE jobs SET state='interrupted',updated_at=? WHERE id=?",(now,job_id))
                db.execute("INSERT INTO events(job_id,type,payload,created_at) VALUES(?,?,?,?)",(job_id,"job.interrupted",json.dumps({"job_id":job_id}),now))
                db.execute("UPDATE job_nodes SET state='interrupted' WHERE job_id=? AND state='running'",(job_id,))
                db.execute("UPDATE jobs SET state='queued',started_at=NULL,finished_at=NULL,updated_at=? WHERE id=?",(now,job_id))
                db.execute("INSERT INTO events(job_id,type,payload,created_at) VALUES(?,?,?,?)",(job_id,"job.queued",json.dumps({"job_id":job_id,"reason":"worker restart"}),now))
            db.execute("COMMIT")
            return len(rows)

    def cancel(self, job_id: str) -> bool:
        now=datetime.now(timezone.utc).isoformat()
        with closing(self.connect()) as db:
            cur=db.execute("UPDATE jobs SET state='cancelled',updated_at=?,finished_at=? WHERE id=? AND state IN ('queued','running')",(now,now,job_id))
            if cur.rowcount:
                db.execute("INSERT INTO events(job_id,type,payload,created_at) VALUES(?,?,?,?)",
                           (job_id,"job.cancelled",json.dumps({"job_id":job_id}),now))
            return cur.rowcount==1

    def get(self, job_id: str) -> dict | None:
        with closing(self.connect()) as db:
            row=db.execute("SELECT * FROM jobs WHERE id=?",(job_id,)).fetchone()
            if not row:return None
            result=dict(row);result["nodes"]=[dict(n) for n in db.execute("SELECT * FROM job_nodes WHERE job_id=? ORDER BY rowid",(job_id,))];return result

    def is_cancelled(self, job_id: str) -> bool:
        with closing(self.connect()) as db:
            return db.execute("SELECT 1 FROM jobs WHERE id=? AND state='cancelled'", (job_id,)).fetchone() is not None

    def node_state(self, job_id: str, node: str, state: str, details: str | None = None) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT INTO job_nodes(job_id,node,state,progress,started_at,finished_at,log_tail) "
                "VALUES(?,?,?,?,?,?,?) ON CONFLICT(job_id,node) DO UPDATE SET state=excluded.state, "
                "progress=excluded.progress,finished_at=excluded.finished_at,log_tail=excluded.log_tail",
                (job_id, node, state, 1.0 if state in {"completed", "cached"} else 0.0, now,
                 None if state == "running" else now, details),
            )
            db.execute(
                "INSERT INTO events(job_id,type,payload,created_at) VALUES(?,?,?,?)",
                (job_id, "node." + state, json.dumps({"job_id": job_id, "node": node}), now),
            )
            db.execute("COMMIT")

    def node_progress(self, job_id: str, node: str, fraction: float) -> None:
        with closing(self.connect()) as db:
            db.execute("UPDATE job_nodes SET progress=? WHERE job_id=? AND node=? AND state='running'",
                       (min(1.0, max(0.0, fraction)), job_id, node))

    def active(self) -> list[dict]:
        """The running job, then the queued ones in the order the worker takes them."""
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM jobs WHERE state IN ('queued','running') "
                "ORDER BY state='running' DESC,priority DESC,created_at")]

    def history(self, limit: int = 20) -> list[tuple[dict, list[dict]]]:
        with closing(self.connect()) as db:
            jobs = [dict(row) for row in db.execute(
                "SELECT * FROM jobs WHERE state='completed' ORDER BY finished_at DESC LIMIT ?", (limit,))]
            return [(job, [dict(node) for node in db.execute("SELECT * FROM job_nodes WHERE job_id=?", (job["id"],))])
                    for job in jobs]

    def list(self, limit: int = 100, *, include_editor: bool = True) -> list[dict]:
        predicate = "" if include_editor else "WHERE kind NOT GLOB 'editor_*'"
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(f"SELECT * FROM jobs {predicate} ORDER BY created_at DESC LIMIT ?", (limit,))]
