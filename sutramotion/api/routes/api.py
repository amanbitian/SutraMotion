from __future__ import annotations
import json
import shutil
import re
from pathlib import Path
from urllib.parse import quote
from pydantic import BaseModel,Field
from fastapi import APIRouter,Depends,Header,HTTPException,Request,Response
from fastapi.responses import StreamingResponse,FileResponse
from sutramotion.api.auth import check_csrf,current_user,create_session,require_role,verify_password
from sutramotion.services import ideas,projects,review,builds,takes,explainers
from sutramotion.services.users import add_user
from sutramotion.gpu import gateway

router=APIRouter(prefix="/api")

def context():
    from sutramotion.api.app import ROOT,DB,connect
    return ROOT,DB,connect

class LoginBody(BaseModel):
    username:str
    password:str

class IdeaBody(BaseModel):
    title:str=Field(min_length=3,max_length=160)
    hook:str=""
    formats:list[str]=[]
    audience:str=""
    notes:str=""
    tags:list[str]=[]

class BuildBody(BaseModel):
    formats:list[str]=["youtube","reel"]
    scope:dict={}
    priority:int=0

class CommentBody(BaseModel):
    target_type:str
    target_id:str
    body:str
    frame:int|None=None
    region:dict|None=None
    parent_id:int|None=None

class ApprovalBody(BaseModel):
    bundle_id:str
    format:str
    played_through:float=Field(ge=0,le=1)


class FactApprovalBody(BaseModel):
    checkpoint: str

@router.post("/login")
def login(body:LoginBody,response:Response,request:Request):
    _,_,connect=context();db=connect()
    try:
        row=db.execute("SELECT * FROM users WHERE name=? OR email=?",(body.username,body.username)).fetchone()
        if not row or not verify_password(body.password,row["password_hash"]):raise HTTPException(401,"Invalid username or password")
        sid,csrf=create_session(db,dict(row));response.set_cookie("sutramotion_session",sid,httponly=True,samesite="lax",secure=request.url.scheme=="https",max_age=43200,path="/")
        return {"user":{"id":row["id"],"name":row["name"],"role":row["role"]},"csrf_token":csrf}
    finally:db.close()

@router.post("/logout")
def logout(response:Response,request:Request,user=Depends(check_csrf)):
    _,_,connect=context();db=connect();db.execute("DELETE FROM sessions WHERE id=?",(request.cookies.get("sutramotion_session"),));db.commit();db.close();response.delete_cookie("sutramotion_session",path="/");return {"status":"ok"}

@router.get("/me")
def me(user=Depends(current_user)):
    return {"id":user["id"],"name":user["name"],"email":user["email"],"role":user["role"],"csrf_token":user["csrf_token"],"no_login":user.get("no_login",False)}

class ModelChoice(BaseModel):
    url:str=Field(default="",max_length=200)
    model:str=Field(default="",max_length=200)

@router.get("/llm")
def llm_status(user=Depends(current_user)):
    return gateway.status()

@router.put("/llm")
def choose_model(body:ModelChoice,user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    try:gateway.save(body.url,body.model)
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc
    return gateway.status()

@router.get("/ideas")
def list_ideas(user=Depends(current_user)):
    _,_,connect=context();db=connect()
    try:return ideas.list_ideas(db)
    finally:db.close()

@router.post("/ideas",status_code=201)
def create_idea(body:IdeaBody,user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    _,_,connect=context();db=connect()
    try:return ideas.create(db,body.title,body.hook,owner_id=user["id"],formats=body.formats,audience=body.audience,notes=body.notes,tags=body.tags)
    finally:db.close()

@router.patch("/ideas/{idea_id}")
def patch_idea(idea_id:int,body:dict,user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    _,_,connect=context();db=connect()
    try:
        found=ideas.update(db,idea_id,body)
        if not found:raise HTTPException(404,"Idea not found")
        return found
    finally:db.close()

@router.post("/ideas/{idea_id}/vote")
def vote_idea(idea_id:int,user=Depends(check_csrf)):
    _,_,connect=context();db=connect()
    try:return {"votes":ideas.vote(db,idea_id,user["id"])}
    finally:db.close()

@router.post("/ideas/{idea_id}/draft")
def draft_idea(idea_id:int,user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    from sutramotion.services.drafting import draft_storyboard

    root,_,connect=context();db=connect();row=ideas.get(db,idea_id);db.close()
    if not row:raise HTTPException(404,"Idea not found")
    directory = projects.rooted_project(root, row["project_id"] or "fixture_demo")
    target = None if row["project_id"] else root / "data" / "idea_drafts" / f"{idea_id}.yaml"
    try:
        return draft_storyboard(directory, row["title"], destination=target)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc

@router.post("/ideas/{idea_id}/convert",status_code=201)
def convert_idea(idea_id:int,user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    root,_,connect=context();db=connect();row=ideas.get(db,idea_id)
    if not row:db.close();raise HTTPException(404,"Idea not found")
    project_id=re.sub(r"[^a-z0-9]+","_",row["title"].lower()).strip("_")[:48] or "idea_project"
    target=root/"projects"/project_id
    if target.exists():db.close();raise HTTPException(409,"Project already exists")
    target.mkdir(parents=True)
    source=root/"projects"/"fixture_demo"
    shutil.copy(source/"project.yaml",target/"project.yaml");shutil.copy(source/"storyboard.yaml",target/"storyboard.yaml")
    project_doc=(target/"project.yaml").read_text().replace("fixture_demo",project_id).replace("SutraMotion Fixture Demo",row["title"])
    (target/"project.yaml").write_text(project_doc)
    db.execute("INSERT INTO projects(id,title,path,created_at,updated_at) VALUES(?,?,?,?,datetime('now'))",(project_id,row["title"],str(target),"now"));db.execute("UPDATE ideas SET project_id=?,status='in_production' WHERE id=?",(project_id,idea_id));db.commit();db.close()
    return {"project_id":project_id}

@router.get("/explainers")
def list_explainers(user=Depends(current_user)):
    root, _, _ = context()
    from sutramotion.services.comfy_art import configured

    return {**explainers.catalog(root), "comfyui": configured()}


@router.post("/explainers", status_code=201)
def create_explainer(body: explainers.Brief, user=Depends(require_role("producer")), csrf=Depends(check_csrf)):
    root, db, _ = context()
    try:
        items = explainers.create(root, body)
        if body.render_now:
            for item in items:
                item["job_id"] = builds.enqueue(root, db, item["id"], item["formats"], {"preview": True})
        return {"projects": items}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/explainers/local", status_code=202)
def queue_local_explainer(body: explainers.Brief, user=Depends(require_role("producer")), csrf=Depends(check_csrf)):
    from sutramotion.jobs.queue import JobQueue

    _, db, _ = context()
    try:
        return explainers.queue_local_film(JobQueue(db), body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/explainers/{project_id}/scenes/{scene_id}/proposal")
def propose_explainer_edit(project_id: str, scene_id: str, body: explainers.Revision,
                           user=Depends(require_role("producer")), csrf=Depends(check_csrf)):
    root, _, _ = context()
    try:
        return explainers.revise(root, project_id, scene_id, body, propose=True)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Explainer not found") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/explainers/{project_id}/scenes/{scene_id}/apply", status_code=202)
def apply_explainer_edit(project_id: str, scene_id: str, body: explainers.ApprovedRevision,
                         user=Depends(require_role("producer")), csrf=Depends(check_csrf)):
    root, db, _ = context()
    try:
        result = explainers.apply_revision(root, project_id, scene_id, body)
        scope = {"preview": True, "scene": scene_id if body.preview else None}
        result["job_id"] = builds.enqueue(root, db, project_id, result["formats"], scope)
        return result
    except FileNotFoundError as exc:
        raise HTTPException(404, "Explainer not found") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/explainers/{project_id}/scenes/{scene_id}/revise", status_code=202)
def revise_explainer(project_id: str, scene_id: str, body: explainers.Revision,
                     user=Depends(require_role("producer")), csrf=Depends(check_csrf)):
    root, db, _ = context()
    try:
        result = explainers.revise(root, project_id, scene_id, body)
        scope = {"preview": True, "scene": scene_id if body.preview else None}
        result["job_id"] = builds.enqueue(root, db, project_id, result["formats"], scope)
        return result
    except FileNotFoundError as exc:
        raise HTTPException(404, "Explainer not found") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/explainers/{project_id}/scenes/{scene_id}/artwork", status_code=202)
def queue_scene_artwork(project_id: str, scene_id: str, user=Depends(require_role("producer")),
                        csrf=Depends(check_csrf)):
    from sutramotion.compile.loader import load_project
    from sutramotion.jobs.queue import JobQueue
    from sutramotion.services.comfy_art import configured

    root, db, _ = context()
    if not configured():
        raise HTTPException(503, "Local ComfyUI has not been enabled for this studio")
    try:
        project, storyboard, _, _ = load_project(projects.rooted_project(root, project_id))
        if not project.motion_style or not any(scene.id == scene_id and scene.template in {"Explainer", "FootageExplainer"}
                                                for scene in storyboard.scenes):
            raise FileNotFoundError(scene_id)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(404, "Explainer scene not found") from exc
    job = JobQueue(db).enqueue(project_id, project.formats, {"scene": scene_id, "preview": True},
                               kind="comfy_art")
    return {"job_id": job}


@router.get("/projects")
def list_projects(user=Depends(current_user)):
    root,_,_=context();return projects.discover(root)

@router.post("/projects",status_code=201)
def create_project(body:dict,user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    root,_,connect=context();project_id=str(body.get("id", ""))
    try:
        projects.create_project(root, project_id, str(body.get("title", project_id)))
    except FileExistsError as exc:
        raise HTTPException(409, "Project already exists") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"id":project_id,"title":body.get("title",project_id)}

@router.get("/projects/{project_id}")
def get_project(project_id:str,user=Depends(current_user)):
    root,_,_=context();data=projects.get(root,project_id)
    if not data:raise HTTPException(404,"Project not found")
    return data


@router.get("/projects/{project_id}/providers")
def get_providers(project_id: str, user=Depends(current_user)):
    root, _, _ = context()
    try:
        return projects.provider_settings(root, project_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Project not found") from exc


@router.put("/projects/{project_id}/providers")
def put_providers(project_id: str, body: dict[str, str], user=Depends(require_role("owner")),
                  csrf=Depends(check_csrf)):
    root, _, _ = context()
    try:
        return projects.provider_settings(root, project_id, body)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Project not found") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

@router.get("/projects/{project_id}/storyboard")
def get_storyboard(project_id:str,raw:bool=False,user=Depends(current_user)):
    root,_,_=context()
    try:
        if raw:
            from ruamel.yaml import YAML
            from sutramotion.engine.hashing import sha256_text

            original = projects.storyboard_path(root, project_id).read_bytes().decode("utf-8")
            return {"yaml_text": original, "revision": sha256_text(original),
                    "storyboard": YAML(typ="rt").load(original)}
        return projects.read_storyboard(root,project_id)
    except FileNotFoundError:raise HTTPException(404,"Project not found")


@router.get("/projects/{project_id}/facts")
def list_facts(project_id: str, user=Depends(current_user)):
    from sutramotion.services.facts import public_facts

    root, _, _ = context()
    try:
        return public_facts(root, project_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Project not found") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/projects/{project_id}/facts/{fact_id}/approve")
def approve_fact(project_id: str, fact_id: str, body: FactApprovalBody,
                 user=Depends(require_role("owner")), csrf=Depends(check_csrf)):
    from sutramotion.services.facts import approve_fact as approve_service

    root, _, _ = context()
    try:
        return approve_service(root, project_id, fact_id, body.checkpoint)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(409, str(exc)) from exc

@router.put("/projects/{project_id}/storyboard")
def put_storyboard(project_id:str,body:dict,user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    root,_,_=context()
    try:
        document=body.get("storyboard")
        if "yaml_text" in body:
            from ruamel.yaml import YAML
            document=YAML(typ="rt").load(body["yaml_text"])
        if not isinstance(document,dict):raise ValueError("storyboard must be a YAML mapping")
        projects.write_storyboard(root, project_id, document, body.get("revision"))
        return {"saved": True}
    except FileNotFoundError:raise HTTPException(404,"Project not found")
    except Exception as exc:raise HTTPException(422,str(exc))

@router.post("/projects/{project_id}/check")
def check_project(project_id:str,draft:bool=False,user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    root,_,_=context()
    try:
        plan,issues=projects.check(root,project_id,draft)
        return {"plan":plan,"issues":[i.model_dump() for i in issues]}
    except FileNotFoundError:raise HTTPException(404,"Project not found")
    except Exception as exc:raise HTTPException(422,str(exc))

@router.post("/projects/{project_id}/builds",status_code=202)
def queue_build(project_id:str,body:BuildBody,user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    root,db_path,_=context()
    try:job_id=builds.enqueue(root,db_path,project_id,body.formats,body.scope,body.priority)
    except (ValueError,FileNotFoundError) as exc:raise HTTPException(422,str(exc))
    return {"job_id":job_id,"state":"queued"}

@router.get("/dashboard")
def dashboard_report(user=Depends(current_user)):
    root,db_path,_=context();from sutramotion.jobs.queue import JobQueue;from sutramotion.services import dashboard
    return dashboard.report(root,JobQueue(db_path))

@router.get("/jobs")
def list_jobs(user=Depends(current_user)):
    root,db_path,_=context();from sutramotion.jobs.queue import JobQueue;from sutramotion.jobs import eta
    from sutramotion.jobs.worker import worker_running
    queue=JobQueue(db_path);left=eta.estimates(root,queue);spent=gateway.tokens();rows=queue.list(include_editor=False)
    alive=worker_running(queue) if any(row["state"]=="queued" for row in rows) else True
    return [{**row,"eta":left.get(row["id"]),"tokens":spent.get(row["project_id"]),"worker":alive} for row in rows]

@router.get("/queue")
def queue_board(user=Depends(current_user)):
    root,db_path,_=context();from sutramotion.jobs.queue import JobQueue;from sutramotion.jobs import ordering
    return ordering.board(root,JobQueue(db_path))

class JobMove(BaseModel):
    to:str

@router.post("/jobs/{job_id}/move")
def move_job(job_id:str,body:JobMove,user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    _,db_path,_=context();from sutramotion.jobs.queue import JobQueue;from sutramotion.jobs import ordering
    try:order=ordering.move(JobQueue(db_path),job_id,body.to)
    except ValueError as exc:raise HTTPException(409,str(exc)) from exc
    return {"order":order}

@router.get("/jobs/{job_id}")
def get_job(job_id:str,user=Depends(current_user)):
    root,db_path,_=context();from sutramotion.jobs.queue import JobQueue;from sutramotion.jobs import eta
    queue=JobQueue(db_path);row=queue.get(job_id)
    if not row or row["kind"].startswith("editor_"):raise HTTPException(404,"Job not found")
    from sutramotion.jobs.worker import worker_running
    alive=worker_running(queue) if row["state"]=="queued" else True
    return {**row,"eta":eta.estimates(root,queue).get(job_id),"tokens":gateway.tokens().get(row["project_id"]),"worker":alive}

@router.post("/worker/start")
def start_worker(user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    """Start the background worker that processes queued films, unless one is already running."""
    import os,subprocess,sys,time
    from sutramotion.jobs.queue import JobQueue;from sutramotion.jobs.worker import worker_running
    root,db_path,_=context();queue=JobQueue(db_path)
    if worker_running(queue):return {"running":True,"started":False}
    log=root/"data"/"worker.log";log.parent.mkdir(parents=True,exist_ok=True)
    flags=(subprocess.DETACHED_PROCESS|subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.CREATE_NO_WINDOW) if os.name=="nt" else 0
    with log.open("ab") as out:
        subprocess.Popen([sys.executable,"-c","from sutramotion.cli import app; app()","worker"],cwd=root,stdin=subprocess.DEVNULL,
                         stdout=out,stderr=out,creationflags=flags,start_new_session=os.name!="nt")
    for _ in range(40):  # The worker takes its lock within a few seconds, or it has failed to start.
        time.sleep(.25)
        if worker_running(queue):return {"running":True,"started":True}
    raise HTTPException(500,"The worker did not start. Details are in data/worker.log.")

@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id:str,user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    _,db_path,_=context();from sutramotion.jobs.queue import JobQueue
    queue=JobQueue(db_path);row=queue.get(job_id)
    if row and row["kind"].startswith("editor_"):raise HTTPException(404,"Job not found")
    if not queue.cancel(job_id):raise HTTPException(409,"Job is no longer cancellable")
    return {"state":"cancelled"}

@router.post("/jobs/{job_id}/retry")
def retry_job(job_id:str,user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    _,db_path,_=context();from sutramotion.jobs.queue import JobQueue
    queue=JobQueue(db_path);old=queue.get(job_id)
    if old and old["kind"].startswith("editor_"):raise HTTPException(404,"Job not found")
    if not old or old["state"] not in {"failed","cancelled","interrupted","quarantined"}:raise HTTPException(409,"Only stopped jobs can be retried")
    if old["kind"] == "story_episode":
        from sutramotion.services.story_studio.store import Conflict, Store

        root, _, _ = context()
        try:
            item = Store(root, queue).retry(old["project_id"], expected_job=job_id)
        except (Conflict, LookupError) as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"job_id": item["job_id"], "state": item["state"]}
    if old["kind"] == "cinematic":
        from sutramotion.services.cinematic.production import retry

        try:
            return retry(queue, old["project_id"], expected_job=job_id)
        except (LookupError, ValueError) as exc:
            raise HTTPException(409, str(exc)) from exc
    import json
    return {"job_id":queue.enqueue(old["project_id"],json.loads(old["formats"]),json.loads(old["payload"]),old["priority"],kind=old["kind"]),"state":"queued"}

@router.get("/projects/{project_id}/takes")
def list_takes(project_id:str,user=Depends(current_user)):
    root,_,_=context();from sutramotion.services.projects import rooted_project
    try:return takes.all_takes(rooted_project(root,project_id))
    except FileNotFoundError:raise HTTPException(404,"Project not found")

@router.post("/projects/{project_id}/segments/{segment_key:path}/retake", status_code=202)
def retake(project_id:str,segment_key:str,user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    from sutramotion.jobs.queue import JobQueue

    root, db_path, _ = context()
    try:
        directory = projects.rooted_project(root, project_id)
        takes.current_segment(directory, segment_key)
        job = JobQueue(db_path).enqueue(project_id, [], {"segment": segment_key}, kind="retake")
    except FileNotFoundError as exc:
        raise HTTPException(404, "Project not found") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"job_id": job, "state": "queued"}

@router.post("/projects/{project_id}/segments/{segment_key:path}/accept")
def accept_take(project_id:str,segment_key:str,body:dict,user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    root,_,_=context();from sutramotion.services.projects import rooted_project
    try:
        scene, segment = segment_key.split("/")
        return takes.accept_take(rooted_project(root,project_id),scene,segment,int(body["take"]),None,user["name"])
    except (ValueError,FileNotFoundError,KeyError) as exc:raise HTTPException(422,str(exc))

@router.get("/comments")
def list_comments(target_type:str,target_id:str,user=Depends(current_user)):
    _,_,connect=context();db=connect()
    try:return [dict(row) for row in db.execute("SELECT * FROM comments WHERE target_type=? AND target_id=? ORDER BY created_at",(target_type,target_id))]
    finally:db.close()

@router.post("/comments",status_code=201)
def comment(body:CommentBody,user=Depends(check_csrf)):
    _,_,connect=context();db=connect()
    try:return review.add_comment(db,body.target_type,body.target_id,body.body,user["id"],frame=body.frame,region=body.region,parent_id=body.parent_id)
    except ValueError as exc:raise HTTPException(422,str(exc))
    finally:db.close()

@router.post("/comments/{comment_id}/resolve")
def resolve(comment_id:int,user=Depends(require_role("reviewer")),csrf=Depends(check_csrf)):
    _,_,connect=context();db=connect();ok=review.resolve_comment(db,comment_id);db.close()
    if not ok:raise HTTPException(404,"Open comment not found")
    return {"resolved":True}

@router.post("/approvals")
def approve(body:ApprovalBody,user=Depends(require_role("reviewer")),csrf=Depends(check_csrf)):
    _,_,connect=context();db=connect()
    try:review.approve_bundle(db,body.bundle_id,user["id"],body.played_through,body.format);return {"approved":True}
    except ValueError as exc:raise HTTPException(409,str(exc))
    finally:db.close()

def _bundle_media_url(root: Path, project_id: str, path: Path) -> str | None:
    projects_dir = root.resolve() / "projects"
    expected = projects_dir / project_id / "build"
    if expected.is_relative_to(projects_dir) and path.is_relative_to(expected):
        return "/api/media/projects/" + quote(path.relative_to(projects_dir).as_posix())
    return None


@router.get("/project-covers")
def list_project_covers(user=Depends(current_user)):
    """Resolve registered covers in one read using the existing authenticated media route."""
    root, _, connect = context()
    db = connect()
    covers = {}
    try:
        for row in db.execute("SELECT project_id, files FROM bundles ORDER BY created_at DESC, id DESC"):
            project_id = row["project_id"]
            if project_id in covers:
                continue
            try:
                entry = json.loads(row["files"])["cover"]
                path = Path(entry["path"]).resolve()
                url = _bundle_media_url(root, project_id, path)
                if url and path.is_file():
                    covers[project_id] = url
            except (KeyError, TypeError, ValueError, OSError):
                continue
        return {"covers": covers}
    finally:
        db.close()


@router.get("/projects/{project_id}/bundles")
def list_bundles(project_id:str,user=Depends(current_user)):
    root,_,connect=context();db=connect()
    try:
        data = []
        for row in db.execute("SELECT * FROM bundles WHERE project_id=? ORDER BY created_at DESC",(project_id,)):
            item = dict(row)
            artifacts = {}
            for role, entry in json.loads(item.pop("files")).items():
                path = Path(entry["path"]).resolve()
                if url := _bundle_media_url(root, project_id, path):
                    artifacts[role] = {**{k: entry[k] for k in ("bytes", "sha256")},
                                       "url": url}
                    if role == "manifest_public":
                        try:
                            manifest = json.loads(path.read_text(encoding="utf-8"))
                            title = manifest.get("title")
                            item["chapters"] = manifest.get("chapters", [])
                            item["render_devices"] = manifest.get("render_devices", {})
                            item["warnings"] = manifest.get("warnings", [])
                            item["stage_seconds"] = manifest.get("stage_seconds", {})
                            item["visual_cache_hits"] = manifest.get("visual_cache_hits")
                            if "motion_style" in manifest:
                                item["scene_preview"] = not manifest["brand_intro_frames"] and len(manifest["scenes"]) == 1
                            if isinstance(title, str):
                                item["title"] = title
                        except (OSError, ValueError, AttributeError):
                            pass
            item["files"] = artifacts
            data.append(item)
        return data
    finally:db.close()

@router.post("/bundles/{bundle_id}/publish")
def publish(bundle_id:str,user=Depends(require_role("producer")),csrf=Depends(check_csrf)):
    root,_,connect=context();db=connect()
    try:
        from sutramotion.services.bundles import publish as publish_service
        output=publish_service(db,root,bundle_id);return {"state":"published","output":str(output)}
    except ValueError as exc:raise HTTPException(409,str(exc))
    finally:db.close()

@router.get("/gpus")
def gpu_status(user=Depends(current_user)):
    from sutramotion.gpu.service import status

    root, _, _ = context()
    return status(root)

@router.put("/gpus/roles")
def gpu_roles(body: dict[str, str], user=Depends(require_role("owner")), csrf=Depends(check_csrf)):
    from sutramotion.gpu.service import update_roles

    root, _, _ = context()
    try:
        return update_roles(root, body)
    except PermissionError as exc:
        raise HTTPException(423, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

@router.get("/events")
def event_stream(request:Request,once:bool=False,last_event_id:str|None=Header(default=None),user=Depends(current_user)):
    from time import monotonic, sleep
    from contextlib import closing

    _,_,connect=context()
    try:
        start = int(last_event_id or 0)
    except ValueError as exc:
        raise HTTPException(400, "invalid event id") from exc

    def stream():
        cursor = start
        deadline = monotonic() + 25
        while True:
            with closing(connect()) as db:
                rows = db.execute("SELECT events.id,events.type,events.payload FROM events "
                                  "LEFT JOIN jobs ON jobs.id=events.job_id WHERE events.id>? "
                                  "AND (jobs.kind IS NULL OR jobs.kind NOT GLOB 'editor_*') "
                                  "ORDER BY events.id LIMIT 100", (cursor,)).fetchall()
            for row in rows:
                cursor = row["id"]
                yield f"id: {cursor}\nevent: {row['type']}\ndata: {row['payload']}\n\n"
            if once or monotonic() >= deadline:
                break
            if not rows:
                yield ": keep-alive\n\n"
                sleep(1)
    return StreamingResponse(stream(),media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})

@router.get("/media/{scope}/{path:path}")
def media(scope:str,path:str,request:Request,user=Depends(current_user)):
    root,_,_=context()
    if scope not in {"cache", "projects"}:
        raise HTTPException(404, "Media scope not found")
    base = root / scope
    relative = Path(path)
    if relative.is_absolute() or any(part.startswith(".") or part == "private" for part in relative.parts):
        raise HTTPException(404, "Media not found")
    if scope == "projects":
        if len(relative.parts) < 3 or relative.parts[1] != "build":
            raise HTTPException(404, "Media not found")
        allowed = root.resolve() / "projects" / relative.parts[0] / "build"
    else:
        allowed = base.resolve()
    candidate = (base / relative).resolve()
    if not allowed.is_relative_to(root.resolve() / scope) or not candidate.is_relative_to(allowed):
        raise HTTPException(404, "Media not found")
    if "private" in candidate.parts or not candidate.is_file():
        raise HTTPException(404, "Media not found")
    if scope == "cache" and candidate.suffix.lower() not in {".wav", ".mp4", ".mkv", ".png", ".srt", ".vtt"}:
        raise HTTPException(404, "Media not found")
    size=candidate.stat().st_size;rng=request.headers.get("range")
    if not rng:return FileResponse(candidate)
    try:
        unit,spec=rng.split("=",1)
        if unit!="bytes":raise ValueError()
        first,last=spec.split("-",1)
        if not first:first=max(0,size-int(last));last=size-1
        else:first=int(first);last=min(int(last) if last else size-1,size-1)
        if first<0 or first>=size or last<first:raise ValueError()
    except ValueError:raise HTTPException(416,"Invalid byte range",headers={"Content-Range":f"bytes */{size}"})
    def chunks():
        with candidate.open("rb") as f:
            f.seek(first);remaining=last-first+1
            while remaining:
                data=f.read(min(1024*1024,remaining))
                if not data:break
                remaining-=len(data);yield data
    return StreamingResponse(chunks(),status_code=206,media_type="application/octet-stream",headers={"Accept-Ranges":"bytes","Content-Range":f"bytes {first}-{last}/{size}","Content-Length":str(last-first+1)})
