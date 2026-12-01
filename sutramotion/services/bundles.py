from __future__ import annotations
import json
import sqlite3
from datetime import date,datetime,timezone
from pathlib import Path
from sutramotion.engine.bundle import bundle_id, publish_bundle
from sutramotion.engine.hashing import file_sha256

def register(db:sqlite3.Connection,project_id:str,fmt:str,build_class:str,files:dict[str,Path],qc_sha:str|None=None)->str:
    roles={"video":files["video"],"captions":files["captions"],"cover":files["cover"],"manifest_public":files["manifest_public"]}
    for role in ("captions_vtt", "chapters"):
        if role in files:
            roles[role] = files[role]
    bid=bundle_id(roles);records={role:{"path":str(path),"sha256":file_sha256(path),"bytes":path.stat().st_size} for role,path in roles.items()}
    db.execute("INSERT OR IGNORE INTO bundles(id,project_id,format,build_class,state,files,created_at,qc_report_sha256) VALUES(?,?,?,?,'qc_passed',?,?,?)",(bid,project_id,fmt,build_class,json.dumps(records),datetime.now(timezone.utc).isoformat(),qc_sha));db.commit();return bid

def approved_files(row: sqlite3.Row) -> dict[str, Path]:
    """Verify the current artifacts still match the registered bundle."""
    records = json.loads(row["files"])
    files = {role: Path(record["path"]) for role, record in records.items()}
    try:
        if any(
            path.stat().st_size != records[role]["bytes"]
            or file_sha256(path) != records[role]["sha256"]
            for role, path in files.items()
        ) or bundle_id(files) != row["id"]:
            raise ValueError("bundle files changed after QC; rebuild and review the new bundle")
    except OSError as exc:
        raise ValueError("a registered bundle file is missing or unreadable") from exc
    return files


def publish(db: sqlite3.Connection, root: Path, bundle_id_value: str) -> Path:
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM bundles WHERE id=?", (bundle_id_value,)).fetchone()
        if row is None:
            raise ValueError("bundle not found")
        if row["build_class"] != "release":
            raise ValueError("draft bundles cannot be published")
        approval = db.execute(
            "SELECT 1 FROM approvals WHERE kind='bundle' AND target_hash=? AND format=? "
            "AND revoked_at IS NULL AND played_through>=0.98",
            (bundle_id_value, row["format"]),
        ).fetchone()
        if row["state"] != "approved" or approval is None:
            raise ValueError("bundle needs a current approval")
        files = approved_files(row)
        target = root / "projects" / row["project_id"] / "build/output/publish" / date.today().isoformat() / row["format"]
        publish_bundle(files, target, expected_id=bundle_id_value)
        db.execute("UPDATE bundles SET state='published' WHERE id=?", (bundle_id_value,))
        return target
