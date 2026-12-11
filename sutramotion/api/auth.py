from __future__ import annotations
import os
import secrets
import sqlite3
from datetime import datetime,timezone
from fastapi import Depends,Header,HTTPException,Request
from argon2 import PasswordHasher,exceptions

hasher=PasswordHasher();RANK={"viewer":0,"reviewer":1,"producer":2,"owner":3}

# Development without a username or password: `sutramotion serve` sets this for the local server.
# `serve --login`, `serve --lan` and a server started any other way ask for a sign-in.
NO_LOGIN_ENV="SUTRAMOTION_NO_LOGIN";NO_PASSWORD="!";LOCAL_HOSTS={"127.0.0.1","localhost","::1"}
DEV_TOKEN=secrets.token_urlsafe(24)

def skips_login(request:Request)->bool:
    # The Host check stops another website from reaching the studio by pointing its own name at this computer.
    return (os.environ.get(NO_LOGIN_ENV)=="1" and request.client is not None
            and request.client.host in LOCAL_HOSTS and request.url.hostname in LOCAL_HOSTS)

def local_owner(db:sqlite3.Connection)->dict:
    # Votes and approvals record who acted, so use the first owner, adding one that cannot sign in if none exists.
    row=db.execute("SELECT * FROM users WHERE role='owner' ORDER BY id LIMIT 1").fetchone()
    if row is None:
        db.execute("INSERT INTO users(name,role,password_hash,created_at) SELECT 'Local dev','owner',?,? "
                   "WHERE NOT EXISTS(SELECT 1 FROM users WHERE role='owner')",
                   (NO_PASSWORD, datetime.now(timezone.utc).isoformat()))
        db.commit()
        row=db.execute("SELECT * FROM users WHERE role='owner' ORDER BY id LIMIT 1").fetchone()
    return {**dict(row),"csrf_token":DEV_TOKEN,"no_login":True}

def current_user(request:Request):
    from sutramotion.api.app import connect
    conn=connect()
    try:
        if skips_login(request):return local_owner(conn)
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
