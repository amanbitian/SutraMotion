from __future__ import annotations

import base64
import os
import shutil
from difflib import SequenceMatcher
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from sutramotion.compile.privacy import scan
from sutramotion.engine.hashing import stable_hash
from sutramotion.gpu.gateway import provider as gateway_provider
from sutramotion.jobs.cancellation import checkpoint
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.nodes.captions import FPS
from sutramotion.services.drafting import request_structured
from sutramotion.services.story_studio.art import portrait
from sutramotion.services.story_studio.contracts import (
    Channel,
    Review,
    Script,
    Shot,
    words,
)
from sutramotion.services.story_studio.planning import finding, spoken
from sutramotion.services.story_studio.store import Store

VISUAL_PROMPT_VERSION = "1"
VISUAL_RUBRIC = {
    "identity": "Compare recurring character design, colors and clothing to the supplied reference portraits.",
    "framing": "Check shot intent, character visibility and composition across all frames.",
    "artifacts": "Look for severe clipping, generated text, corrupt frames and large unexpected changes.",
}


def image_part(image: Image.Image) -> dict:
    image = image.convert("RGB")
    image.thumbnail((384, 384))
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=88)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + encoded}}


def visual_review(store: Store, episode_id: str, index: int, folder: Path,
                  channel: Channel, cast: dict, scene: Shot, render: dict) -> dict:
    model = os.environ.get("SUTRAMOTION_STORY_VISION_MODEL")
    if not model:
        raise RuntimeError("Set SUTRAMOTION_STORY_VISION_MODEL to use independent visual review")
    engine = gateway_provider(model_env="SUTRAMOTION_STORY_VISION_MODEL")
    key = stable_hash({"render": render["files"], "model": model, "prompt": VISUAL_PROMPT_VERSION})
    name = f"visual:{render['video']}"
    report = store.get(episode_id, name)
    if not report or report["key"] != key:
        parts = [{"type": "text", "text": f"Shot {index}. Setting {scene.setting}. Framing {scene.framing}. "
                  f"Evaluate these IDs: {VISUAL_RUBRIC}. The references are followed by opening, middle and closing frames."}]
        for actor_id in scene.cast:
            canvas = Image.new("RGB", (460, 580), "#bcb6c4")
            sprite = portrait(cast[actor_id])
            canvas.paste(sprite, mask=sprite)
            parts.append(image_part(canvas))
        with TemporaryDirectory(prefix=".visual-", dir=folder) as scratch:
            sample = Path(scratch) / "frame.png"
            for frame in (0, render["frames"] // 2, render["frames"] - 2):
                sample.unlink(missing_ok=True)
                run_ffmpeg(["-v", "error", "-ss", f"{frame / FPS:.6f}", "-i", str(folder / render["video"]),
                            "-frames:v", "1", "-update", "1", str(sample)], timeout=30)
                with Image.open(sample) as image:
                    parts.append(image_part(image))
        messages = [
            {"role": "system", "content": "Independently review the animated shot using all samples. "
             "Report one finding for each rubric ID, with a concrete observation and no scene numbers. "
             "Mark uncertainty as unverified. Score visible quality from 0 to 100."},
            {"role": "user", "content": parts},
        ]
        result = Review.model_validate_json(request_structured(
            engine, messages, Review, timeout=180, max_tokens=1000, role="visual_critic",
        ))
        checkpoint()
        if len(result.findings) != len(VISUAL_RUBRIC) or {item.id for item in result.findings} != VISUAL_RUBRIC.keys():
            raise RuntimeError(f"The visual reviewer did not assess all criteria for scene {index}")
        report = {**result.model_dump(), "key": key, "model": model}
        for item in report["findings"]:
            if scan(item["observation"], root=store.root, allow_percentages=True):
                item["observation"] = "Observation withheld by the local privacy scan"
        store.put(episode_id, name, report)
    passed = report["score"] >= channel.minimum_visual_score and all(
        item["outcome"] == "pass" for item in report["findings"])
    if not passed:
        return finding("visual", False, "", f"Scene {index} scored {report['score']}/100 or failed a visual requirement")
    return finding("visual", True, f"Scene {index} scored {report['score']}/100", "")


def speech_review(root: Path, staging: Path, channel: Channel, script: Script) -> dict:
    from sutramotion.services.footage import transcribe

    shutil.copyfile(staging / "mix.wav", staging / "presenter.wav")
    measured = words(" ".join(clip.text for clip in transcribe(root, staging).values()))
    lines = [line for scene in script.scenes for line in scene.lines]
    intended = words(" ".join(spoken(channel, line) for line in lines))
    likeness = SequenceMatcher(None, intended, measured, autojunk=False).ratio()
    claims = [words(spoken(channel, line)) for line in lines if line.claim_id]
    verbatim = all(any(measured[index:index + len(claim)] == claim
                       for index in range(len(measured) - len(claim) + 1)) for claim in claims)
    passed = likeness >= .88 and verbatim
    return finding("speech", passed,
                   f"Speech matches {likeness:.0%} of the expected transcript with approved claims intact",
                   f"Speech match is {likeness:.0%} or approved claim wording is missing")
