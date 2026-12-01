from __future__ import annotations
import secrets
import sqlite3
from datetime import datetime,timezone
from fastapi import Depends,Header,HTTPException,Request
from argon2 import PasswordHasher,exceptions

hasher=PasswordHasher();RANK={"viewer":0,"reviewer":1,"producer":2,"owner":3}

def current_user(request:Request):
    from sutramotion.api.app import connect
    conn=connect()
    try:
        sid=request.cookies.get("sutramotion_session")
        if not sid:raise HTTPException(401,"Login required")
        row=conn.execute("SELECT users.*,sessions.csrf_token,sessions.expires_at FROM sessions JOIN users ON users.id=sessions.user_id WHERE sessions.id=?",(sid,)).fetchone()
        if not row:raise HTTPException(401,"Session expired")
        if datetime.fromisoformat(row["expires_at"])<datetime.now(timezone.utc):conn.execute("DELETE FROM sessions WHERE id=?",(sid,));conn.commit();raise HTTPException(401,"Session expired")
        request.state.csrf_token=row["csrf_token"]
        return dict(row)
    finally:conn.close()

def require_role(role:str):
    def dependency(user=Depends(current_user)):
        if RANK.get(user["role"],-1)<RANK[role]:raise HTTPException(403,"Insufficient role")
        return user
    return dependency

def check_csrf(user=Depends(current_user),x_sutramotion:str|None=Header(default=None)):
    if not x_sutramotion or not secrets.compare_digest(x_sutramotion,user["csrf_token"]):raise HTTPException(403,"Invalid request token")
    return user

def create_session(db:sqlite3.Connection,user:dict)->tuple[str,str]:
    sid=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(24);expires=datetime.now(timezone.utc).replace(microsecond=0)
    from datetime import timedelta
    expires+=timedelta(hours=12)
    db.execute("INSERT INTO sessions(id,user_id,csrf_token,expires_at) VALUES(?,?,?,?)",(sid,user["id"],csrf,expires.isoformat()));db.commit();return sid,csrf

def verify_password(password:str,password_hash:str)->bool:
    try:return hasher.verify(password_hash,password)
    except (exceptions.VerifyMismatchError,exceptions.InvalidHashError):return False
