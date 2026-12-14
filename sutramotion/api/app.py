from __future__ import annotations
from pathlib import Path
import sys
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sutramotion.api.routes.api import router
from sutramotion.api.routes.cinematic import router as cinematic_router
from sutramotion.api.routes.story_studio import router as story_studio_router
from sutramotion.api.routes.presenter_profiles import router as presenter_profiles_router
from sutramotion.api.routes.presenter_editor import router as presenter_editor_router
from sutramotion.api.routes.motion import router as motion_router
from sutramotion.api.routes.ai_editor import router as ai_editor_router
from sutramotion.api.routes.editing_skills import router as editing_skills_router

ROOT=Path(__file__).resolve().parents[2]
DB=ROOT/"data"/"sutramotion.db"
app=FastAPI(title="SutraMotion",version="0.4.0")

@app.middleware("http")
async def check_for_new_pages(request,call_next):
    # Without this a browser may keep yesterday's scripts and styles after the studio is updated.
    response=await call_next(request)
    if request.url.path in {"/", "/ai-editor"} or request.url.path.startswith("/web/"):response.headers["Cache-Control"]="no-cache"
    return response

app.mount("/web",StaticFiles(directory=ROOT/"web"),name="web")
app.mount("/assets",StaticFiles(directory=ROOT/"web/assets"),name="assets")
app.include_router(router)
app.include_router(cinematic_router)
app.include_router(story_studio_router)
app.include_router(presenter_profiles_router)
app.include_router(presenter_editor_router)
app.include_router(motion_router)
app.include_router(ai_editor_router)
app.include_router(editing_skills_router)

def connect():
    import sqlite3
    DB.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(DB,timeout=10);db.row_factory=sqlite3.Row
    db.executescript((ROOT/"sutramotion/db/schema.sql").read_text(encoding="utf-8"))
    return db

@app.get("/api/health")
def health():
    from sutramotion.gpu.config import load_config

    return {"app": "SutraMotion", "status": "ready",
            "gpu": "configured" if sys.platform == "linux" and load_config(ROOT).enabled else "disabled"}

@app.get("/")
def home():return FileResponse(ROOT/"web/index.html")


@app.get("/ai-editor")
def ai_editor():
    return FileResponse(ROOT / "web/ai-editor.html")
