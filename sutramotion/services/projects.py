from __future__ import annotations
import json
import re
from tempfile import TemporaryDirectory
from pathlib import Path
from ruamel.yaml import YAML
from sutramotion.engine.locking import file_lock
from sutramotion.engine.hashing import sha256_text
from sutramotion.compile.compiler import compile_project
from sutramotion.compile.loader import load_yaml, save_yaml
from sutramotion.models.project import Project

STAGES=("script","voice","animate","review","published")

def discover(root:Path)->list[dict]:
    result=[]
    for path in sorted((root/"projects").glob("*/project.yaml")):
        try:
            doc=YAML(typ="safe").load(path.read_text(encoding="utf-8"));story=YAML(typ="safe").load((path.parent/"storyboard.yaml").read_text(encoding="utf-8"))
            scenes=story.get("scenes",[]);total=sum(len(scene.get("segments",[])) for scene in scenes)
            accepted=0
            takes=path.parent/"takes.yaml"
            if takes.is_file():accepted=len(YAML(typ="safe").load(takes.read_text(encoding="utf-8")) or {})
            try:_,issues=compile_project(path.parent);script_done=not any(i.severity=="error" for i in issues)
            except Exception:script_done=False
            progress={"script":100 if script_done else 0,"voice":round(accepted/max(1,total)*100),"animate":0,"review":0,"published":0}
            done=[progress[k] >= 100 for k in STAGES]
            stage=STAGES[min(sum(done),len(STAGES)-1)]
            result.append({"id":doc["id"],"title":doc["title"],"path":str(path.parent),"stage":stage,"progress":progress,"scenes":len(scenes),"formats":doc.get("formats",[]),"build_class":"draft"})
        except Exception:continue
    return result

def get(root:Path,project_id:str)->dict|None:
    return next((p for p in discover(root) if p["id"]==project_id),None)

def storyboard_path(root:Path,project_id:str)->Path:
    path=(root/"projects"/project_id/"storyboard.yaml").resolve();projects=(root/"projects").resolve()
    if not path.is_relative_to(projects) or not path.is_file():raise FileNotFoundError(project_id)
    return path

def read_storyboard(root:Path,project_id:str)->dict:
    return YAML(typ="rt").load(storyboard_path(root,project_id).read_text(encoding="utf-8"))

def write_storyboard(root: Path, project_id: str, doc: dict, revision: str | None = None) -> None:
    path = storyboard_path(root, project_id)
    expected = None
    if revision is not None:
        from sutramotion.compile.loader import load_project
        from sutramotion.compile.planner import compile_plan
        from sutramotion.models.storyboard import Storyboard

        expected = path.read_bytes()
        if sha256_text(expected.decode("utf-8")) != revision:
            raise ValueError("The storyboard changed. Reload before saving.")
        project, _, facts, lexicon = load_project(path.parent)
        story = Storyboard.model_validate(doc)
        _, issues = compile_plan(project, story, facts, lexicon, path.parent, draft=True)
        errors = [issue.message for issue in issues if issue.severity == "error"]
        if errors:
            raise ValueError(" ".join(errors[:5]))
    replace_storyboard(path, doc, expected)


def replace_storyboard(path: Path, document: dict, expected: bytes | None = None) -> None:
    with file_lock(path.parent / ".storyboard.lock"):
        if expected is not None and path.read_bytes() != expected:
            raise ValueError("The storyboard changed during this revision. Reload it and try again.")
        with TemporaryDirectory(prefix=".storyboard-", dir=path.parent) as directory:
            pending = Path(directory) / path.name
            save_yaml(pending, document)
            pending.replace(path)

def check(root:Path,project_id:str,draft:bool=False)->tuple[dict,list]:
    path=rooted_project(root,project_id)
    plan,issues=compile_project(path,draft=draft)
    from sutramotion.compile.compiler import write_report
    write_report(path,plan,issues)
    return plan,issues

def rooted_project(root:Path,project_id:str)->Path:
    if not project_id.replace("_","").isalnum():raise ValueError("invalid project id")
    path=(root/"projects"/project_id).resolve()
    if not path.is_relative_to((root/"projects").resolve()) or not (path/"project.yaml").is_file():raise FileNotFoundError(project_id)
    return path


def project_argument(root: Path, value: str) -> str:
    requested = Path(value)
    if requested.name == value:
        return value
    directory = (root / requested).resolve()
    if directory.parent != (root / "projects").resolve():
        raise ValueError("project directory must be directly under projects/")
    return directory.name


def create_project(root: Path, project_id: str, title: str) -> Path:
    if not re.fullmatch(r"[a-z0-9_]{1,64}", project_id):
        raise ValueError("project ID must use lowercase letters, digits and underscores")
    if not title.strip() or len(title) > 160:
        raise ValueError("project title must contain 1–160 characters")
    parent = root / "projects"
    target = parent / project_id
    if target.exists():
        raise FileExistsError(project_id)
    source = parent / "fixture_demo"
    config, _ = load_yaml(source / "project.yaml")
    config["id"], config["title"] = project_id, title.strip()
    with TemporaryDirectory(prefix=".create-", dir=parent) as directory:
        staging = Path(directory)
        project = staging / "project"
        project.mkdir()
        save_yaml(project / "project.yaml", config)
        (project / "storyboard.yaml").write_bytes((source / "storyboard.yaml").read_bytes())
        project.rename(target)
    return target


def provider_settings(root: Path, project_id: str, updates: dict | None = None) -> dict:
    path = rooted_project(root, project_id) / "project.yaml"
    doc, _ = load_yaml(path)
    if updates is not None:
        allowed = {
            "tts": {"kokoro", "espeak", "recorded", "qwen3tts", "voxcpm"},
            "align": {"none", "proportional", "whisperx"},
        }
        if set(updates) - set(allowed) - {"tts_voice"}:
            raise ValueError("only speech and alignment providers may be updated here")
        providers = doc.setdefault("providers", {})
        for key, value in updates.items():
            if key == "tts_voice":
                continue
            if not isinstance(value, str) or value not in allowed[key]:
                raise ValueError(f"unsupported {key} provider")
            if providers.get(key, {}).get("name") != value:
                providers[key] = {"name": value}
        if providers.get("tts", {}).get("name") == "voxcpm" and "tts_voice" in updates:
            from sutramotion.services.presenter_profiles import clone_database, voice_reference
            voice = updates["tts_voice"]
            voice_reference(clone_database(), voice)
            providers["tts"]["voice"] = voice
        validated = Project.model_validate(doc)
        with TemporaryDirectory(prefix=".settings-", dir=path.parent) as directory:
            pending = Path(directory) / path.name
            save_yaml(pending, doc)
            pending.replace(path)
    else:
        validated = Project.model_validate(doc)
    return validated.providers.model_dump()
