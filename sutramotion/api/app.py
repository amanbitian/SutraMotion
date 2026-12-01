from __future__ import annotations
from pathlib import Path
import sys
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sutramotion.api.routes.api import router

ROOT=Path(__file__).resolve().parents[2]
DB=ROOT/"data"/"sutramotion.db"
app=FastAPI(title="SutraMotion",version="0.4.0")
app.mount("/web",StaticFiles(directory=ROOT/"web"),name="web")
app.mount("/assets",StaticFiles(directory=ROOT/"web/assets"),name="assets")
app.include_router(router)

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
