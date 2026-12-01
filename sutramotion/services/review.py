from __future__ import annotations
import json
import sqlite3
from datetime import datetime,timezone

def add_comment(db:sqlite3.Connection,target_type:str,target_id:str,body:str,author_id:int,*,frame:int|None=None,region:dict|None=None,parent_id:int|None=None)->dict:
    if target_type not in {"idea","scene","bundle"}:raise ValueError("invalid comment target")
    if not body.strip():raise ValueError("comment body is required")
    cur=db.execute("INSERT INTO comments(target_type,target_id,frame,region,body,author_id,parent_id,created_at) VALUES(?,?,?,?,?,?,?,?)",(target_type,target_id,frame,json.dumps(region) if region else None,body.strip(),author_id,parent_id,datetime.now(timezone.utc).isoformat()));db.commit()
    return dict(db.execute("SELECT * FROM comments WHERE id=?",(cur.lastrowid,)).fetchone())

def resolve_comment(db:sqlite3.Connection,comment_id:int)->bool:
    cur=db.execute("UPDATE comments SET resolved_at=? WHERE id=? AND resolved_at IS NULL",(datetime.now(timezone.utc).isoformat(),comment_id));db.commit();return cur.rowcount==1

def approve_bundle(db:sqlite3.Connection,bundle_id:str,user_id:int,played_through:float,format_name:str)->None:
    from sutramotion.services.bundles import approved_files

    if not 0.98 <= played_through <= 1.0:
        raise ValueError("approval requires at least 98 percent watched at one times speed")
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM bundles WHERE id=?", (bundle_id,)).fetchone()
        if not row or row["build_class"] != "release":
            raise ValueError("draft or missing bundles cannot be approved")
        if row["format"] != format_name:
            raise ValueError("approval format does not match the bundle")
        if row["state"] != "qc_passed":
            raise ValueError("bundle must pass QC before approval")
        approved_files(row)
        db.execute(
            "INSERT INTO approvals(kind,target_hash,format,reviewer_id,played_through,created_at) "
            "VALUES('bundle',?,?,?,?,?)",
            (bundle_id, format_name, user_id, played_through, datetime.now(timezone.utc).isoformat()),
        )
        db.execute("UPDATE bundles SET state='approved' WHERE id=?", (bundle_id,))
