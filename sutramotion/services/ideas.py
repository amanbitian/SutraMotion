from __future__ import annotations
import json
import sqlite3
from datetime import datetime, timezone

STATUSES={"inbox","developing","ready","shortlisted","scripting","in_production","published","parked"}
def now()->str:return datetime.now(timezone.utc).isoformat()

def create(db:sqlite3.Connection,title:str,hook:str="",*,owner_id:int|None=None,formats:list[str]|None=None,audience:str="",notes:str="",tags:list[str]|None=None)->dict:
    if not title.strip():raise ValueError("idea title is required")
    cur=db.execute("INSERT INTO ideas(title,hook,formats,audience,notes,tags,status,owner_id,created_at,updated_at) VALUES(?,?,?,?,?,?,'inbox',?,?,?)",(title.strip(),hook.strip(),json.dumps(formats or []),audience,notes,json.dumps(tags or []),owner_id,now(),now()));db.commit()
    return get(db,cur.lastrowid)

def get(db:sqlite3.Connection,idea_id:int)->dict|None:
    row=db.execute("SELECT i.*, (SELECT COUNT(*) FROM votes v WHERE v.idea_id=i.id) AS votes FROM ideas i WHERE id=?",(idea_id,)).fetchone()
    return dict(row) if row else None

def list_ideas(db:sqlite3.Connection)->list[dict]:
    return [dict(row) for row in db.execute("SELECT i.*, (SELECT COUNT(*) FROM votes v WHERE v.idea_id=i.id) AS votes FROM ideas i ORDER BY i.updated_at DESC")]

def update(db:sqlite3.Connection,idea_id:int,values:dict)->dict|None:
    allowed={"title","hook","formats","audience","notes","tags","status"};values={k:v for k,v in values.items() if k in allowed}
    if "status" in values and values["status"] not in STATUSES:raise ValueError("invalid ideas status")
    for key in ("formats","tags"):
        if key in values:values[key]=json.dumps(values[key])
    if values:
        clause=", ".join(f"{key}=?" for key in values)
        db.execute(f"UPDATE ideas SET {clause},updated_at=? WHERE id=?",(*values.values(),now(),idea_id));db.commit()
    return get(db,idea_id)

def vote(db:sqlite3.Connection,idea_id:int,user_id:int)->int:
    try:db.execute("INSERT INTO votes(idea_id,user_id) VALUES(?,?)",(idea_id,user_id))
    except sqlite3.IntegrityError:db.execute("DELETE FROM votes WHERE idea_id=? AND user_id=?",(idea_id,user_id))
    db.commit();row=db.execute("SELECT COUNT(*) FROM votes WHERE idea_id=?",(idea_id,)).fetchone();return int(row[0])
