from __future__ import annotations

import json
import os
from pathlib import Path

from sutramotion.engine.runtime import env_python
from sutramotion.jobs.cancellation import run_process
from sutramotion.models.cuemap import CueMap, Word

ROOT = Path(__file__).resolve().parents[3]
MODELS = Path("/media/pratap/Models/SutraMotion")


def model_path() -> Path:
    return Path(os.environ.get("SUTRAMOTION_MODEL_ROOT", MODELS)) / "wav2vec2-base-960h"


def align_words(path: Path, cuemap: CueMap, spoken: dict[str, str], display: dict[str, str],
                provider: dict) -> list[Word]:
    interpreter = env_python(ROOT / ".venv-align")
    model = model_path()
    if not interpreter.is_file() or not (model / "model.safetensors").is_file():
        raise RuntimeError("WhisperX environment or local alignment model is missing")
    request, output = path.with_suffix(".align-input.json"), path.with_suffix(".align-output.json")
    request.write_text(json.dumps([
        {"id": segment.id, "start": segment.start / 30, "end": (segment.start + segment.frames) / 30,
         "text": spoken[segment.id]}
        for segment in cuemap.segments
    ]), encoding="utf-8")
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
           "NLTK_DATA": os.environ.get("SUTRAMOTION_NLTK_DATA", str(Path.home() / ".local/share/sutramotion/nltk")),
           "OMP_NUM_THREADS": "2", "SUTRAMOTION_DEVICE": "cpu"}
    argv = [str(interpreter), "-m", "sutramotion.providers.align.whisperx_worker",
            str(model), str(path), str(request), str(output)]
    try:
        if provider.get("gpu_role") == "align":
            from sutramotion.gpu.service import scheduler

            result, _ = scheduler(ROOT).run("align", argv, cwd=ROOT, env=env, timeout=240)
        else:
            result = run_process(argv, cwd=ROOT, env=env, timeout=240)
        if result.returncode:
            raise RuntimeError("WhisperX could not align the known script")
        aligned = {span["segment_id"]: span["words"] for span in json.loads(output.read_text())}
        words = []
        from sutramotion.providers.align.proportional import align_proportional

        fallback = align_proportional(display, cuemap)
        for segment in cuemap.segments:
            actual = aligned.get(segment.id, [])
            expected = display[segment.id].split()
            if len(actual) != len(expected) or any("start" not in item or "end" not in item for item in actual):
                words.extend(word for word in fallback if word.segment_id == segment.id)
                continue
            start_limit = segment.start
            end_limit = segment.start + segment.frames
            if len(expected) > segment.frames:
                words.extend(word for word in fallback if word.segment_id == segment.id)
                continue
            for index, (text, item) in enumerate(zip(expected, actual)):
                last_end = end_limit - len(expected) + index + 1
                start = max(start_limit, min(last_end - 1, round(item["start"] * 30)))
                end = max(start + 1, min(last_end, round(item["end"] * 30)))
                start_limit = end
                words.append(Word(text=text, segment_id=segment.id, start=start, end=end))
        return words
    finally:
        request.unlink(missing_ok=True)
        output.unlink(missing_ok=True)
