from __future__ import annotations

import typer
import uvicorn
from rich import print
from pathlib import Path

from sutramotion.services.ai_editor.cli import editor

app = typer.Typer(name="sutramotion", no_args_is_help=True, help="SutraMotion production studio")
gpu = typer.Typer(help="GPU assignments, calibration, training claims, and benchmarks")
idea = typer.Typer(help="Manage production ideas")
user = typer.Typer(help="Manage local studio accounts")
voice = typer.Typer(help="Voice tools")
avatar = typer.Typer(help="Presenter rig utilities")
app.add_typer(gpu, name="gpu"); app.add_typer(idea, name="idea"); app.add_typer(user, name="user"); app.add_typer(voice, name="voice"); app.add_typer(avatar, name="avatar")
app.add_typer(editor, name="editor")


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8420, lan: bool = False, login: bool = False) -> None:
    """Serve the studio. On this computer it needs no sign-in; --login and --lan ask for one."""
    import os
    from contextlib import closing
    from sutramotion.api.app import connect
    from sutramotion.api.auth import NO_LOGIN_ENV, NO_PASSWORD
    if lan:
        with closing(connect()) as db:
            if db.execute("SELECT COUNT(*) FROM users WHERE role='owner' AND password_hash!=?", (NO_PASSWORD,)).fetchone()[0] < 1:
                raise typer.BadParameter("LAN mode requires an owner account")
        host="0.0.0.0"
    elif host not in {"127.0.0.1","localhost","::1"}:
        raise typer.BadParameter("non-local binding requires --lan and an owner account")
    if lan or login:
        os.environ.pop(NO_LOGIN_ENV, None)
    else:
        os.environ[NO_LOGIN_ENV] = "1"
        print("Sign-in is off for this computer. Use --login to turn it on.")
    uvicorn.run("sutramotion.api.app:app", host=host, port=port)


@app.command()
def doctor() -> None:
    """Report core setup without probing GPUs or starting model workers."""
    import importlib.util, shutil, sqlite3, sys
    from sutramotion.engine.runtime import env_python
    from sutramotion.providers.tts.espeak import executable
    from sutramotion.providers.tts.kokoro import MODEL, ROOT

    checks={"Python >= 3.11":sys.version_info >= (3,11),"FastAPI":importlib.util.find_spec("fastapi") is not None,"Pydantic v2":importlib.util.find_spec("pydantic") is not None,"SQLite >= 3.35":sqlite3.sqlite_version_info >= (3,35),"FFmpeg":shutil.which("ffmpeg") is not None,"ffprobe":shutil.which("ffprobe") is not None,"espeak-ng":executable() is not None}
    print("[bold]SutraMotion doctor[/bold] · Core and CPU provider checks")
    for name,ok in checks.items():print(f"{'[green]OK[/green]' if ok else '[yellow]MISSING[/yellow]'} {name}")
    optional = {
        "Kokoro CPU model and environment": (MODEL / "kokoro-v1_0.pth").is_file() and (env_python(ROOT / ".venv-tts-kokoro")).is_file(),
        "Qwen3-TTS provider environment": (env_python(ROOT / ".venv-tts-qwen")).is_file(),
        "Rhubarb": shutil.which("rhubarb") is not None,
        "Manim": importlib.util.find_spec("manim") is not None,
    }
    for name, ok in optional.items():
        print(f"{'[green]OK[/green]' if ok else 'OPTIONAL MISSING'} {name}")
    if not all(checks.values()):raise typer.Exit(6)


@app.command()
def init(project: str = typer.Option("new_project", "--project")) -> None:
    """Create a starter project directory."""
    from sutramotion.api.app import ROOT
    from sutramotion.avatar.placeholder import create_placeholder_rig
    from sutramotion.services.projects import create_project

    try:
        target = create_project(ROOT, project, project.replace("_", " ").title())
    except (ValueError, FileExistsError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    rig = ROOT / "assets/avatar/placeholder_v1"
    if not (rig / "rig.yaml").exists():
        create_placeholder_rig(rig)
    print(f"Created {target}")


@app.command()
def check(project: str, draft: bool = typer.Option(False, "--draft")) -> None:
    """Compile story inputs, write plan.json and a claims report."""
    from pathlib import Path
    from sutramotion.compile.compiler import compile_project, write_report
    target = Path(project)
    if not target.exists(): raise typer.BadParameter(f"project not found: {project}")
    try:
        plan, issues = compile_project(target, draft=draft)
        write_report(target, plan, issues)
    except Exception as exc:
        print(f"[red]E_SCHEMA[/red] {exc}")
        raise typer.Exit(2) from exc
    for issue in issues:
        color = "yellow" if issue.code.startswith("W_") else "red"
        print(f"[{color}]{issue.code}[/{color}] {issue.message}")
    print(f"Build class: {plan['build_class']}. Plan and claims report written to {target / 'build/compiled'}")
    if any(issue.code.startswith("E_") for issue in issues): raise typer.Exit(2)


@app.command()
def build(project: str, format: str = typer.Option("all", "--format"), scene: str | None = typer.Option(None,"--scene"), until: str | None = typer.Option(None,"--until"), foreground: bool = False, preview: bool = False, hook: str | None = None) -> None:
    """Queue or run the fallback-first CPU draft build."""
    from sutramotion.api.app import DB,ROOT
    from sutramotion.services.builds import enqueue,run_build
    from sutramotion.compile.loader import load_project
    from sutramotion.services.projects import project_argument, rooted_project

    try:
        project = project_argument(ROOT, project)
        configured, *_ = load_project(rooted_project(ROOT, project))
    except (ValueError, FileNotFoundError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    formats=configured.formats if format=="all" else [part.strip() for part in format.split(",") if part.strip()]
    scope = {"scene": scene, "until": until, "preview": preview, "hook": hook}
    if foreground:
        try:result=run_build(ROOT,project,formats,db_path=DB,**scope);print(result)
        except Exception as exc:print(f"[red]Build failed:[/red] {exc}");raise typer.Exit(3) from exc
    else:
        try:job=enqueue(ROOT,DB,project,formats,scope);print(f"Queued job {job}")
        except Exception as exc:print(f"[red]Could not queue build:[/red] {exc}");raise typer.Exit(2) from exc


@app.command()
def worker() -> None:
    """Process local builds and narration jobs."""
    from threading import Event, Thread
    from time import monotonic
    from sutramotion.api.app import DB,ROOT
    from sutramotion.gpu.config import load_config
    from sutramotion.gpu.service import monitor
    from sutramotion.jobs.queue import EDITOR_JOB_KINDS, JobQueue
    from sutramotion.jobs.worker import run_loop
    from sutramotion.services.builds import run_build
    from sutramotion.services.story_studio.store import Store
    queue=JobQueue(DB)
    stories = Store(ROOT, queue)
    next_schedule_check = 0.0

    def schedule_due():
        nonlocal next_schedule_check
        current = monotonic()
        if current >= next_schedule_check:
            next_schedule_check = current + 10
            try:
                stories.schedule_due()
            except (OSError, ValueError) as exc:
                typer.echo(f"Story Studio schedule check failed: {exc}", err=True)
            from sutramotion.motion_engine.production import tick

            try:
                tick(queue)
            except (OSError, ValueError) as exc:
                typer.echo(f"Motion schedule check failed: {exc}", err=True)

    def handle(job):
        import json
        if job["kind"] in EDITOR_JOB_KINDS:
            from sutramotion.services.ai_editor.jobs import handle as handle_editor

            handle_editor(ROOT, queue, job)
            return
        payload=json.loads(job["payload"])
        if job["kind"] == "presenter_train":
            from sutramotion.services.presenter_training import train

            train(ROOT, queue, job, payload)
            return
        if job["kind"] == "presenter_film":
            from sutramotion.services.presenter_editor import render_film

            render_film(ROOT, queue, job, payload)
            return
        if job["kind"] == "presenter_generate":
            from sutramotion.services.presenter_generation import run

            run(ROOT, queue, job, payload)
            return
        if job["kind"] == "presenter_composition":
            from sutramotion.services.presenter_composition import render
            from sutramotion.jobs.worker import stage

            with stage(queue, job["id"], "Compose presenter video"):
                render(ROOT, job["id"], payload)
            return
        if job["kind"] == "story_episode":
            from sutramotion.services.story_studio.pipeline import run_episode

            run_episode(ROOT, queue, job)
            return
        if job["kind"] == "cinematic":
            from sutramotion.services.cinematic.production import run_production

            run_production(ROOT, queue, job)
            return
        if job["kind"] == "explainer_create":
            from sutramotion.services.explainers import run_local_film

            run_local_film(ROOT, queue, job)
            return
        if job["kind"] == "retake":
            from sutramotion.services.projects import rooted_project
            from sutramotion.services.takes import retake

            retake(rooted_project(ROOT, job["project_id"]), payload["segment"])
            return
        if job["kind"] == "comfy_art":
            from sutramotion.services.comfy_art import generate

            queue.node_state(job["id"], "comfy_art", "running")
            try:
                generate(ROOT, job["project_id"], payload["scene"])
            except Exception:
                queue.node_state(job["id"], "comfy_art", "failed")
                raise
            queue.node_state(job["id"], "comfy_art", "completed")
        scope = {key: payload[key] for key in ("scene", "until", "preview", "hook") if key in payload}
        from functools import partial

        run_build(ROOT,job["project_id"],json.loads(job["formats"]),db_path=DB,
                  progress=partial(queue.node_state, job["id"]),motion_revision=payload.get("motion_revision", ""),**scope)
    stop = Event()
    import sys

    gpu_enabled = sys.platform == "linux" and load_config(ROOT).enabled
    gpu_monitor = Thread(target=monitor, args=(ROOT, DB, stop), daemon=True) if gpu_enabled else None
    if gpu_monitor:
        gpu_monitor.start()
    print("Starting worker with GPU scheduling." if gpu_enabled else "Starting CPU-only worker.")
    try:
        run_loop(queue,handle,tick=schedule_due)
    except KeyboardInterrupt:
        print("Worker stopped.")
    finally:
        stop.set()


@app.command()
def status(project: str) -> None:
    from sutramotion.services.projects import get
    from sutramotion.api.app import ROOT
    row=get(ROOT,project)
    if not row:raise typer.BadParameter(f"unknown project {project}")
    print(row)
@app.command()
def explain(project: str, node: str) -> None:
    from sutramotion.compile.compiler import compile_project
    from sutramotion.services.projects import rooted_project
    from sutramotion.api.app import ROOT
    path=rooted_project(ROOT,project);plan,_=compile_project(path,draft=True)
    print(f"{project}/{node}: plan {plan['plan_hash']}; inputs include project, fact snapshot, template params and upstream artifacts")
@app.command()
def audio(project: str, scene: str | None = typer.Option(None,"--scene"), retake: str | None = typer.Option(None,"--retake"), accept: str | None = typer.Option(None,"--accept")) -> None:
    from sutramotion.api.app import ROOT, connect
    from sutramotion.services import takes
    from sutramotion.services.builds import run_build
    from sutramotion.services.projects import project_argument, rooted_project

    try:
        project = project_argument(ROOT, project)
        path = rooted_project(ROOT, project)
        if retake and accept:
            raise ValueError("choose either --retake or --accept")
        if retake:
            print(takes.retake(path, f"{scene}/{retake}" if scene else retake))
        elif accept:
            from contextlib import closing
            from getpass import getpass
            from sutramotion.api.auth import verify_password

            key, number = accept.rsplit(":", 1)
            scene_id, segment_id = (f"{scene}/{key}" if scene else key).split("/")
            account = typer.prompt("Producer or owner account")
            password = getpass("Password: ")
            with closing(connect()) as db:
                row = db.execute("SELECT * FROM users WHERE name=?", (account,)).fetchone()
            if not row or row["role"] not in {"producer", "owner"} or not verify_password(password, row["password_hash"]):
                raise ValueError("invalid producer or owner credentials")
            print(takes.accept_take(path, scene_id, segment_id, int(number), None, row["name"]))
        else:
            print(run_build(ROOT, project, scene=scene, until="scene_audio"))
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        raise typer.BadParameter(str(exc)) from exc
@app.command()
def draft(project: str, topic: str = typer.Option(...,"--topic"), scenes: int = typer.Option(4,"--scenes",min=1,max=20), seconds: int = typer.Option(30,"--seconds",min=5,max=600)) -> None:
    from sutramotion.api.app import ROOT
    from sutramotion.services.drafting import draft_storyboard
    from sutramotion.services.projects import project_argument, rooted_project

    try:
        target = rooted_project(ROOT, project_argument(ROOT, project))
        result = draft_storyboard(target, topic, scenes=scenes, seconds=seconds)
        print(f"Saved draft with {len(result['storyboard']['scenes'])} scenes to {target / 'storyboard.draft.yaml'}")
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        raise typer.BadParameter(str(exc)) from exc
@app.command("motion-styles")
def motion_styles() -> None:
    """List Programmable Motion style IDs and versions."""
    from sutramotion.motion_engine.registry import styles

    for style in styles().values():
        typer.echo(f"{style.id} {style.version}  {style.name}")


@app.command()
def explainer(
    idea: str, style: str = "swiss", seconds: int = 30, format: str = "youtube",
    episodes: int = 1, voice: str = "am_michael", sound: str = "score",
    character: bool = True, reuse_style: str | None = None, style_name: str = "",
    plan: Path | None = None, script: Path | None = None, photo: Path | None = None, music: Path | None = None,
    style_reference: Path | None = None, footage: Path | None = None, screen: Path | None = None,
    foreground: bool = False, motion_style: str | None = None, motion_device: str = "cpu",
) -> None:
    """Create and render an animated explainer or a consistently styled series."""
    import base64
    import json

    from sutramotion.api.app import DB, ROOT
    from sutramotion.motion_engine.contracts import Direction, Manifest, StyleRef
    from sutramotion.motion_engine.registry import resolve
    from sutramotion.services.builds import enqueue, run_build
    from sutramotion.services.explainers import Brief, CutFilm, FilmPlan, create
    from sutramotion.services.footage import MEDIA_LIMIT

    def asset(path: Path | None, limit: int = 12 * 1024**2) -> str | None:
        if path is None:
            return None
        if path.stat().st_size > limit:
            raise ValueError(f"{path.name} exceeds {limit // 1024**2} MB")
        return base64.b64encode(path.read_bytes()).decode("ascii")

    try:
        motion = None
        if motion_style:
            direction = Direction(style=StyleRef(id=motion_style))
            resolve(direction)
            motion = Manifest(direction=direction, device=motion_device)
        brief = Brief(idea=idea, script=script.read_text(encoding="utf-8-sig") if script else None,
                      style={"preset": style}, seconds=seconds, format=format, motion=motion,
                      episodes=episodes, voice=voice, audio=sound, character=character,
                      reuse_style=reuse_style, style_name=style_name, photo=asset(photo),
                      music=asset(music), style_reference=asset(style_reference), footage=asset(footage, MEDIA_LIMIT),
                      screen=asset(screen, MEDIA_LIMIT))
        schema = CutFilm if footage else FilmPlan
        authored = schema.model_validate_json(plan.read_text(encoding="utf-8")) if plan else None
        result = create(ROOT, brief, authored)
        for item in result:
            if foreground:
                output = run_build(ROOT, item["id"], preview=True, db_path=DB)
                item["videos"] = {k: v["video"] for k, v in output["formats"].items()}
            else:
                item["job_id"] = enqueue(ROOT, DB, item["id"], item["formats"], {"preview": True})
        typer.echo(json.dumps(result, indent=2))
    except (ValueError, OSError, RuntimeError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command()
def revise_explainer(project: str, scene: str, instruction: str, full: bool = False) -> None:
    """Revise one explainer scene and queue the updated clip or full draft."""
    import json

    from sutramotion.api.app import DB, ROOT
    from sutramotion.services.builds import enqueue
    from sutramotion.services.explainers import Revision, revise

    try:
        result = revise(ROOT, project, scene, Revision(instruction=instruction))
        result["job_id"] = enqueue(ROOT, DB, project, result["formats"],
                                   {"preview": True, "scene": None if full else scene})
        typer.echo(json.dumps(result, indent=2))
    except (ValueError, OSError, RuntimeError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command()
def qc(project: str, format: str | None = typer.Option(None, "--format")) -> None:
    from sutramotion.nodes.qc import check_video
    from sutramotion.api.app import ROOT
    from sutramotion.services.projects import project_argument, rooted_project

    path = rooted_project(ROOT, project_argument(ROOT, project)) / "build/output"
    reports=[]
    for fmt,(width,height) in {"youtube":(1920,1080),"reel":(1080,1920)}.items():
        if format not in {None, fmt}:
            continue
        files = list(path.glob(f"*/*/**/{fmt}/final.mp4"))
        if files:
            target = max(files, key=lambda item: item.stat().st_mtime_ns)
            reports.append((fmt,check_video(target,width,height)))
    if not reports:raise typer.BadParameter("no rendered video outputs found")
    for row in reports:print(row)
@app.command()
def approve(bundle_id: str, format: str = typer.Option(...,"--format"), username: str = typer.Option(...,"--user"), played_through: float = typer.Option(...,"--played-through",min=0.98,max=1.0)) -> None:
    import sqlite3
    from getpass import getpass
    from sutramotion.api.app import DB
    from sutramotion.api.auth import verify_password
    from sutramotion.services.review import approve_bundle
    with sqlite3.connect(DB) as db:
        db.row_factory=sqlite3.Row
        row=db.execute("SELECT id,role,password_hash FROM users WHERE name=?",(username,)).fetchone()
        password = getpass("Password: ")
        if not row or row["role"] not in {"reviewer","producer","owner"} or not verify_password(password, row["password_hash"]):
            raise typer.BadParameter("valid reviewer credentials are required")
        approve_bundle(db,bundle_id,row["id"],played_through,format)
    print(f"Approved release bundle {bundle_id}")
@app.command()
def publish(project: str, format: str = typer.Option(...,"--format")) -> None:
    import sqlite3
    from sutramotion.api.app import DB,ROOT
    from sutramotion.services.bundles import publish as publish_bundle
    with sqlite3.connect(DB) as db:
        db.row_factory=sqlite3.Row
        rows=db.execute("SELECT id FROM bundles WHERE project_id=? AND format=? AND state='approved' ORDER BY created_at DESC",(project,format)).fetchall()
        if not rows:raise typer.BadParameter("no approved release bundle is available")
        output=publish_bundle(db,ROOT,rows[0][0])
    print(f"Published to {output}")
@app.command()
def gc(dry_run: bool = typer.Option(True,"--dry-run/--delete")) -> None:
    from sutramotion.engine.cache import Cache
    from sutramotion.engine.pins import Pins
    from sutramotion.api.app import ROOT
    cache=Cache(ROOT/"cache");removed=cache.gc(Pins(ROOT/"data/pins.json").load(),dry_run=dry_run)
    for path,size in removed:print(f"{'Would remove' if dry_run else 'Removed'} {path} ({size} bytes)")
@voice.command("bakeoff")
def voice_bakeoff(providers: str = typer.Option("kokoro,espeak", "--providers"),
                  project: str | None = None) -> None:
    from sutramotion.api.app import ROOT
    from sutramotion.services.bakeoff import bakeoff
    from sutramotion.services.projects import project_argument, rooted_project

    try:
        directory = rooted_project(ROOT, project_argument(ROOT, project)) if project else None
        print(bakeoff(ROOT, [name.strip() for name in providers.split(",")], project=directory))
    except (OSError, ValueError, RuntimeError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@user.command("add")
def user_add(name: str, role: str = typer.Option("viewer", "--role"), email: str | None = typer.Option(None,"--email")) -> None:
    from getpass import getpass
    from sutramotion.services.users import add_user
    from sutramotion.api.app import connect
    password=getpass("Password (12+ characters): ");confirm=getpass("Repeat password: ")
    if password!=confirm:raise typer.BadParameter("passwords do not match")
    db=connect()
    try:user_id=add_user(db,name,password,role,email);print(f"Created {role} account #{user_id}")
    except Exception as exc:raise typer.BadParameter(str(exc)) from exc
    finally:db.close()


@idea.command("add")
def idea_add(title: str, hook: str = "") -> None:
    import sqlite3
    from pathlib import Path
    from sutramotion.services.ideas import create
    dbpath=Path("data/sutramotion.db"); dbpath.parent.mkdir(exist_ok=True)
    db=sqlite3.connect(dbpath); db.row_factory=sqlite3.Row; db.executescript(Path("sutramotion/db/schema.sql").read_text())
    print(create(db,title,hook))


@idea.command("list")
def idea_list() -> None:
    from pathlib import Path
    import sqlite3
    p=Path("data/sutramotion.db")
    if not p.exists(): print("No ideas yet."); return
    db=sqlite3.connect(p);db.row_factory=sqlite3.Row
    from sutramotion.services.ideas import list_ideas
    for row in list_ideas(db):print(row)


@gpu.command("list")
def gpu_list() -> None:
    from sutramotion.api.app import ROOT
    from sutramotion.gpu.service import status

    print(status(ROOT))


@gpu.command("roles")
def gpu_roles() -> None:
    from sutramotion.api.app import ROOT
    from sutramotion.gpu.config import load_config

    print(load_config(ROOT).model_dump(mode="json")["roles"])


@gpu.command("claim")
def gpu_claim(kind: str = typer.Option("training", "--for"), uuid: list[str] = typer.Option(...),
              pid: int = typer.Option(..., min=1), note: str = "") -> None:
    from sutramotion.api.app import ROOT
    from sutramotion.gpu.service import claim

    if kind != "training":
        raise typer.BadParameter("only training claims are supported")
    try:
        claim(ROOT, uuid, pid, note=note)
    except (ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    print("Training claim recorded and leases released.")


@gpu.command("release")
def gpu_release(kind: str = typer.Option("training", "--for"), pid: int | None = None,
                force: bool = False) -> None:
    import os
    from sutramotion.api.app import ROOT
    from sutramotion.gpu.service import release

    if kind != "training":
        raise typer.BadParameter("only training claims are supported")
    try:
        release(ROOT, pid or os.getppid(), force=force)
    except (ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
@gpu.command("bench")
def gpu_bench() -> None:
    """Report the status of the steady-state benchmark."""
    from sutramotion.api.app import ROOT

    if (ROOT / "config/gpu_bench.json").is_file():
        print((ROOT / "config/gpu_bench.json").read_text(encoding="utf-8"))
    else:
        print("The full steady-state benchmark is pending. See docs/gpu.md for the short-test results.")
@gpu.command("calibrate")
def gpu_calibrate() -> None:
    import sys

    from sutramotion.api.app import ROOT
    from sutramotion.gpu.service import calibrate

    try:
        print(calibrate(ROOT, Path(sys.executable)))
    except (OSError, ValueError, RuntimeError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@avatar.command("check")
def avatar_check(rig: str) -> None:
    from sutramotion.avatar.rig import validate_rig
    try:print(validate_rig(Path(rig)))
    except Exception as exc:raise typer.BadParameter(str(exc)) from exc
