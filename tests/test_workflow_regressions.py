from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path
from time import monotonic

import pytest

from sutramotion.gpu.config import Assignment, Card, GpuConfig
from sutramotion.gpu.devices import Device
from sutramotion.gpu.scheduler import RoleSkipped, Scheduler, worker_environment
from sutramotion.gpu.training import write_claim
from sutramotion.jobs.cancellation import JobCancelled, cancellable, run_process
from sutramotion.services.bundles import publish, register
from sutramotion.services.review import approve_bundle


def test_release_requires_matching_approval_and_unchanged_artifacts(tmp_path):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    schema = Path(__file__).resolve().parents[1] / "sutramotion/db/schema.sql"
    db.executescript(schema.read_text())
    files = {role: tmp_path / f"{role}.txt" for role in ("video", "captions", "cover", "manifest_public")}
    for name, file in files.items():
        file.write_text(name)
    bid = register(db, "fixture_demo", "youtube", "release", files)
    with pytest.raises(ValueError, match="format does not match"):
        approve_bundle(db, bid, 1, 1.0, "reel")
    approve_bundle(db, bid, 1, 1.0, "youtube")
    files["video"].write_text("edited after review")
    with pytest.raises(ValueError, match="files changed"):
        publish(db, tmp_path, bid)
    files["video"].write_text("video")
    published = publish(db, tmp_path, bid)
    assert (published / "video.txt").read_text() == "video"
    assert (published / "SHA256SUMS").is_file()


def test_job_cancellation_interrupts_an_active_child():
    started = monotonic()
    with cancellable(lambda: monotonic() - started > 0.2), pytest.raises(JobCancelled):
        run_process([sys.executable, "-c", "import time; time.sleep(10)"])
    assert monotonic() - started < 5


def test_dual_gpu_claims_isolation_and_fallback(tmp_path):
    first, second = "GPU-aaaaaaaaaaaaaaaa", "GPU-bbbbbbbbbbbbbbbb"
    cards = {"a": Card(uuid=first, name_hint="R9700", vram_gb_hint=32),
             "b": Card(uuid=second, name_hint="9070", vram_gb_hint=16)}
    cfg = GpuConfig(enabled=True, cards=cards, concurrent_lanes_allowed=True,
                    roles={"tts": Assignment(card="a", fallback="cpu"),
                           "drafter": Assignment(card="b", fallback="skip")},
                    training_claim_file=tmp_path / "claim.json",
                    legacy_training_lock=tmp_path / "legacy.lock", lease_dir=tmp_path / "leases")

    class Fake:
        devices = [Device(first, "03", total_mb=32768, temperature_c=40),
                   Device(second, "07", total_mb=16384, temperature_c=40)]

        def list(self):
            return self.devices

    fake = Fake()
    scheduler = Scheduler(cfg, fake, {first: "03", second: "07"})
    with scheduler.lease("tts") as voice, scheduler.lease("drafter") as draft:
        assert (voice.uuid, draft.uuid) == (first, second)
        assert worker_environment(cfg, voice.uuid, {"HIP_VISIBLE_DEVICES": "1"}) == {
            "ROCR_VISIBLE_DEVICES": first, "SUTRAMOTION_DEVICE": "gpu", "SUTRAMOTION_GPU_UUID": first,
        }
        with scheduler.lease("tts") as busy:
            assert busy.uuid is None and busy.reason == "busy"
    write_claim(cfg, [first], os.getpid())
    with pytest.raises(FileExistsError):
        write_claim(cfg, [second], os.getpid())
    with scheduler.lease("tts") as claimed, scheduler.lease("drafter") as free:
        assert claimed.uuid is None and claimed.reason == "claimed_training"
        assert free.uuid == second
    fake.devices[1].temperature_c = 86
    with pytest.raises(RoleSkipped, match="paused_thermal"), scheduler.lease("drafter"):
        pass
    fake.devices[1].temperature_c = 79
    fake.devices[1].pids[123] = 1024
    with pytest.raises(RoleSkipped, match="occupied_external"), scheduler.lease("drafter"):
        pass


def test_local_drafter_validates_and_keeps_production_script(tmp_path, monkeypatch):
    import json
    import shutil
    from io import BytesIO

    from sutramotion.compile.loader import load_project
    from sutramotion.services import drafting

    source = Path(__file__).resolve().parents[1]
    for name in ("config", "public_facts"):
        shutil.copytree(source / name, tmp_path / name)
    project = tmp_path / "projects/fixture_demo"
    shutil.copytree(source / "projects/fixture_demo", project, ignore=shutil.ignore_patterns("build"))
    saved = (project / "storyboard.yaml").read_bytes()
    _, storyboard, *_ = load_project(project)
    requests = []

    class FakeEndpoint:
        def open(self, request, *, timeout):
            if request.full_url.endswith("/api/health"):
                return BytesIO(b'{"service":"dual-gpu-studio","network":{"bind_host":"127.0.0.1"}}')
            body = json.loads(request.data)
            requests.append(body)
            assert body["response_format"]["type"] == "json_schema"
            content = "incorrect draft" if len(requests) == 1 else storyboard.model_dump_json(by_alias=True)
            return BytesIO(json.dumps({"choices": [{"message": {"content": content}}]}).encode())

    monkeypatch.setenv("SUTRAMOTION_DUAL_GPU_URL", "http://127.0.0.1:8090/v1")
    monkeypatch.setenv("SUTRAMOTION_LLM_MODEL", "fake-local-model")
    from sutramotion.gpu import gateway

    monkeypatch.setattr(gateway, "build_opener", lambda *_: FakeEndpoint())
    result = drafting.draft_storyboard(project, "An example topic", scenes=2, seconds=20)
    assert result["status"] == "drafted" and len(requests) == 2
    assert (project / "storyboard.draft.yaml").is_file()
    assert (project / "storyboard.yaml").read_bytes() == saved


def test_accepted_take_cannot_silently_change(tmp_path, monkeypatch):
    from sutramotion.services import takes

    output = tmp_path / "take.wav"
    output.write_bytes(b"original")
    monkeypatch.setattr(takes, "current_segment", lambda *_: ("welcome", {"spoken_text": "Story."}))
    row = takes.next_take(tmp_path, "welcome", "s1", "recorded", "Story.", output.name)
    accepted = takes.accept_take(tmp_path, "welcome", "s1", row["take"], None, "reviewer")
    assert takes.accepted_take(tmp_path, [accepted], "Story.", "recorded")
    output.write_bytes(b"modified")
    assert takes.accepted_take(tmp_path, [accepted], "Story.", "recorded") is None
    with pytest.raises(ValueError, match="take audio changed"):
        takes.accept_take(tmp_path, "welcome", "s1", row["take"], None, "reviewer")


def test_video_encoder_uses_the_calibrated_pci_slot(tmp_path, monkeypatch):
    import subprocess
    from types import SimpleNamespace
    import sutramotion.gpu.video_encode as video

    uuid = "GPU-aaaaaaaaaaaaaaaa"

    class Engine:
        calibrated = {uuid: "0000:07:00.0"}

        def run(self, role, command, **kwargs):
            assert role == "video_reel"
            gpu = command(uuid)
            cpu = command(None)
            assert "vaapi=sutra:/dev/dri/by-path/pci-0000:07:00.0-render" in gpu
            assert "setsar=1,format=nv12,hwupload" in gpu
            assert "h264_vaapi" in gpu and "libx264" in cpu
            assert "h264_vaapi" not in cpu
            return subprocess.CompletedProcess(gpu, 0, "", ""), uuid

    class Enabled:
        enabled = True
        roles = {"video_reel": object()}

    monkeypatch.setattr(video, "load_config", lambda *_: Enabled())
    monkeypatch.setattr(video, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(video, "scheduler", lambda *_: Engine())
    monkeypatch.setattr(video, "_binary", lambda _: "/usr/bin/ffmpeg")
    assert video.encode_video(
        tmp_path, "reel", work=tmp_path, inputs=["-i", "body.mp4"],
        filters="setsar=1", output_args=["out.mp4"],
    ) == ("h264_vaapi", uuid, False)
