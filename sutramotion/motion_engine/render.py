"""Isolated browser rendering and the existing avatar overlay contract."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from subprocess import TimeoutExpired
from threading import BoundedSemaphore

from PIL import Image

from sutramotion.engine.hashing import file_sha256, stable_hash
from sutramotion.jobs.cancellation import run_process
from sutramotion.media.ffmpeg import _binary, run_ffmpeg

ASSETS = Path(__file__).parent
BROWSER_SLOTS = BoundedSemaphore(2)


def fingerprint() -> str:
    return stable_hash([file_sha256(ASSETS / name) for name in (
        "render.py", "render.cjs", "scene.js", "registry.py", "contracts.py", "styles.json", "timeline.py",
        "physics.cjs", "package-lock.json", "assets.py", "assurance.py", "story.py", "story.js")])


def render_reviewed(plan: dict, output: Path, fmt: dict, *, root: Path, avatar: Path | None = None, cache=None) -> dict:
    from .assurance import review

    reports = []
    for attempt in range(2):
        if attempt:
            plan = {**plan, "direction": {**plan["direction"], "camera": "still", "effects": "none",
                    "transition": "cut", "intensity": min(plan["direction"]["intensity"], 0.35)}}
        qa = render(plan, output, fmt, avatar=avatar, cache=cache)
        report = review(root, output, plan)
        reports.append(report)
        if report["passed"]:
            qa["visual_review"] = reports
            output.with_suffix(".qa.json").write_text(json.dumps(qa, ensure_ascii=False), encoding="utf-8")
            return qa
    findings = ", ".join(item["id"] for item in reports[-1]["findings"] if item["outcome"] != "pass")
    raise ValueError(f"Visual review failed after one repair ({reports[-1]['score']}/100). {findings}")


def render(plan: dict, output: Path, fmt: dict, *, avatar: Path | None = None, cache=None) -> dict:
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Programmable Motion requires Node.js")
    config = output.with_name("motion-input.json")
    config.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    if plan["direction"]["solver"] == "rapier":
        local = output.with_name("physics.json")
        key = stable_hash([plan["seed"],plan["frames"],plan["direction"]["complexity"],
                           plan["direction"]["physics"],fingerprint()])

        def simulate() -> None:
            try:
                result = run_process([node, str(ASSETS / "physics.cjs"), str(config), str(local)], timeout=60)
            except TimeoutExpired as exc:
                raise RuntimeError("Rapier exceeded the 60 second simulation limit") from exc
            if result.returncode:
                raise RuntimeError("Rapier simulation failed. Run npm ci in sutramotion/motion_engine. "
                                   + result.stderr[-800:])

        if cache:
            with cache.lock("motion_physics_v1", key):
                if not cache.valid("motion_physics_v1", key):
                    simulate()
                    cache.commit("motion_physics_v1", key, output.parent, [local.name])
                data = json.loads((cache.entry("motion_physics_v1", key) / local.name).read_text(encoding="utf-8"))
        else:
            simulate()
            data = json.loads(local.read_text(encoding="utf-8"))
        plan = {**plan, "physics":data}
        config.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    browser_output = output.with_name("base.mp4") if avatar else output
    command = [node, str(ASSETS / "render.cjs"), str(config), str(browser_output), _binary("ffmpeg")]
    attempts = [plan["device"], "cpu"]
    error = ""
    with BROWSER_SLOTS:
        for mode in attempts:
            try:
                result = run_process([*command, mode], timeout=max(180, plan["frames"] / 3))
            except TimeoutExpired:
                error = "Browser rendering exceeded the scene time limit"
                continue
            if result.returncode == 0:
                break
            error = result.stderr[-1400:].strip()
            if "text does not fit" in error or "frame verification" in error or "narration cue" in error:
                raise ValueError(error)
        else:
            raise RuntimeError(f"Programmable Motion could not render the selected scene: {error}")
    qa = json.loads(browser_output.with_suffix(".qa.json").read_text(encoding="utf-8"))
    png = browser_output.with_suffix(".png")
    with Image.open(png) as still:
        if still.size != (plan["width"], plan["height"]) or max(
            hi - lo for lo, hi in still.convert("RGB").resize((32,32)).getextrema()
        ) < 15:
            raise ValueError("Motion scene produced an invalid or blank still")
    if avatar:
        band = fmt.get("avatar_band")
        pos = f"W-w-{fmt['safe']['right']}:{band[1]}-h" if band else f"W-w-{fmt['safe']['right']}:H-h-{fmt['safe']['bottom']}"
        run_ffmpeg(["-i", str(browser_output), "-i", str(avatar), "-filter_complex",
                    f"[0:v][1:v]overlay={pos}:eof_action=pass[v]", "-map", "[v]", "-an",
                    "-frames:v", str(plan["frames"]), "-c:v", "libx264", "-preset", "veryfast",
                    "-pix_fmt", "yuv420p", str(output)], timeout=600)
        run_ffmpeg(["-ss", str((plan["frames"]-1)/30), "-i", str(output), "-frames:v", "1",
                    str(output.with_suffix(".png"))], timeout=30)
    qa["mode"] = mode
    if "physics" in plan:
        qa["physics"] = {key:plan["physics"][key] for key in ("solver","version","timestepHz")}
    if "sprite" in plan:
        qa["sprite_atlas_hash"] = plan["sprite"]["hash"]
    output.with_suffix(".qa.json").write_text(json.dumps(qa, ensure_ascii=False), encoding="utf-8")
    return qa
