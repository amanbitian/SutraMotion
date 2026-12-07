"""Fine-tune VoxCPM2 LoRA from disjoint training and validation recordings."""
from __future__ import annotations

import json
import os
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from sutramotion.jobs.worker import stage
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.models.base import Strict
from sutramotion.providers.presenter.settings import engine_path, offline_environment
from sutramotion.services.presenter_generation import versions
from sutramotion.services.presenter_profiles import clone_database, training_asset


class Sample(Strict):
    asset: str = Field(pattern=r"^[a-f0-9]{32}$")
    text: str = Field(min_length=1, max_length=6000)


class Training(Strict):
    voice: str = Field(pattern=r"^[a-f0-9]{32}$")
    train: list[Sample] = Field(min_length=2, max_length=40)
    validation: list[Sample] = Field(min_length=1, max_length=10)
    iterations: int = Field(default=100, ge=20, le=1000)
    authorized: Literal[True]

    @model_validator(mode="after")
    def disjoint_samples(self):
        assets = [item.asset for item in [*self.train, *self.validation]]
        if len(assets) != len(set(assets)):
            raise ValueError("Use different recordings for every training and validation sample")
        return self


def adapter_path(root: Path, job_id: str) -> Path:
    from sutramotion.services.presenter_composition import output_path
    return output_path(root, job_id).with_suffix(".zip")


def completed_adapter(root: Path, queue, adapter: str, voice: str, version: str) -> Path:
    path = adapter_path(root, adapter)
    job = queue.get(adapter)
    if not job or job["kind"] != "presenter_train" or job["state"] != "completed" or not path.is_file():
        raise ValueError("Choose a completed voice adapter")
    record = json.loads(job["payload"])
    if record["training"]["voice"] != voice or record["voice_version"] != version:
        raise ValueError("Voice adapter requires the same authorized voice profile version used in training")
    return path


def sample_path(root: Path, queue, asset: str) -> Path:
    from sutramotion.services.presenter_editor import asset_path

    with closing(queue.connect()) as db:
        local = db.execute("SELECT kind FROM presenter_assets WHERE id=?", (asset,)).fetchone()
        if local:
            if local[0] not in {"audio", "recording"}:
                raise ValueError("Training requires audio or a recording with speech")
            return asset_path(root, db, asset)
    return training_asset(clone_database(), asset)


def train(root: Path, queue, job: dict, payload: dict) -> None:
    request = Training.model_validate(payload["training"])
    if versions(queue.db_path, request.voice, None)["voice_version"] != payload["voice_version"]:
        raise ValueError("Voice profile version changed before training")
    from sutramotion.gpu.presenter_runtime import run

    python = engine_path("voxcpm", "python", "SUTRAMOTION_VOXCPM_PYTHON")
    model = engine_path("voxcpm", "model", "SUTRAMOTION_VOXCPM_MODEL")
    repo = engine_path("voxcpm", "training_repo", "SUTRAMOTION_VOXCPM_TRAINING_REPO")
    script = repo / "scripts/train_voxcpm_finetune.py"
    if not python.is_file() or not (model / "model.safetensors").is_file() or not script.is_file():
        raise RuntimeError("Configure the VoxCPM interpreter, local weights and training repository")
    output = adapter_path(root, job["id"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="training-", dir=output.parent) as directory:
        work = Path(directory).resolve()
        with stage(queue, job["id"], "Prepare training recordings"):
            manifests = {}
            for group, samples in (("train", request.train), ("validation", request.validation)):
                rows = []
                for index, sample in enumerate(samples):
                    source = sample_path(root, queue, sample.asset)
                    wave = work / f"{group}-{index}.wav"
                    run_ffmpeg(["-i", str(source), "-map", "0:a:0", "-ac", "1", "-ar", "16000", str(wave)], timeout=120)
                    rows.append(json.dumps({"audio":str(wave), "text":sample.text}, ensure_ascii=False))
                manifest = work / f"{group}.jsonl"
                manifest.write_text("\n".join(rows) + "\n", encoding="utf-8")
                manifests[group] = str(manifest)
        checkpoint = work / "checkpoints"
        steps = request.iterations
        config = {"pretrained_path":str(model), "train_manifest":manifests["train"],
                  "val_manifest":manifests["validation"], "sample_rate":16000, "out_sample_rate":48000,
                  "save_path":str(checkpoint), "tensorboard":str(work / "tensorboard"),
                  "batch_size":1, "grad_accum_steps":4, "num_workers":0, "preprocessing_num_workers":1,
                  "num_iters":steps, "max_steps":steps, "warmup_steps":min(steps//10,50),
                  "save_interval":max(10,steps//2), "valid_interval":max(10,steps//2), "log_interval":10,
                  "learning_rate":0.0001, "weight_decay":0.01, "max_grad_norm":1.0,
                  "lambdas":{"loss/diff":1.0,"loss/stop":1.0},
                  "lora":{"enable_lm":True,"enable_dit":True,"enable_proj":False,"r":32,"alpha":32,"dropout":0.0}}
        config_path = work / "training.yaml"
        config_path.write_text(json.dumps(config), encoding="utf-8")
        with stage(queue, job["id"], "Train VoxCPM2 adapter"):
            env = {**offline_environment(work), "WORLD_SIZE":"1", "RANK":"0", "LOCAL_RANK":"0",
                   "PYTHONPATH":str(repo / "src") + os.pathsep + os.environ.get("PYTHONPATH", "")}
            entry = Path(__file__).parents[1] / "providers/presenter/train_entry.py"
            result = run(root, "voice_training", [str(python), str(entry), str(script), "--config_path", str(config_path)],
                         cwd=repo, env=env, timeout=7200)
            if result.returncode:
                raise RuntimeError("Voice training failed: " + (result.stderr or result.stdout)[-1200:])
            weights = max((item for item in checkpoint.rglob("lora_weights.safetensors")
                           if item.with_name("lora_config.json").is_file()),
                          key=lambda item: item.stat().st_mtime, default=None)
            if weights is None:
                raise RuntimeError("Training completed without an adapter checkpoint")
            package = work / "adapter.zip"
            with zipfile.ZipFile(package, "w") as archive:
                archive.write(weights, weights.name)
                archive.write(weights.with_name("lora_config.json"), "lora_config.json")
            package.replace(output)
