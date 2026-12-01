from __future__ import annotations
import sqlite3
from datetime import datetime,timezone
from argon2 import PasswordHasher

ROLES={"owner","producer","reviewer","viewer"}
hasher=PasswordHasher()

def add_user(db:sqlite3.Connection,name:str,password:str,role:str,email:str|None=None)->int:
    if role not in ROLES:raise ValueError("role must be owner, producer, reviewer, or viewer")
    if len(password)<12:raise ValueError("password must be at least twelve characters")
    cur=db.execute("INSERT INTO users(name,email,role,password_hash,created_at) VALUES(?,?,?,?,?)",(name,email,role,hasher.hash(password),datetime.now(timezone.utc).isoformat()));db.commit();return int(cur.lastrowid)
