from __future__ import annotations

import os
from subprocess import CompletedProcess
from types import SimpleNamespace

import pytest

import sutramotion.gpu.scheduler as gpu_scheduler
from sutramotion.gpu import editor_video
from sutramotion.gpu.config import Assignment, Card, GpuConfig
from sutramotion.gpu.devices import Device
from sutramotion.gpu.scheduler import Scheduler
from sutramotion.gpu.training import write_claim
from sutramotion.jobs.cancellation import JobCancelled
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.ai_editor import media, render
from sutramotion.services.ai_editor.timeline import Clip, Profile, Timeline

YOUTUBE_GPU = "GPU-aaaaaaaaaaaaaaaa"
REEL_GPU = "GPU-bbbbbbbbbbbbbbbb"


@pytest.fixture
def calibrated_scheduler(monkeypatch, tmp_path):
    config = GpuConfig(
        enabled=True,
        cards={"r9700": Card(uuid=YOUTUBE_GPU, name_hint="R9700", vram_gb_hint=32),
               "rx9070xt": Card(uuid=REEL_GPU, name_hint="RX 9070 XT", vram_gb_hint=16)},
        roles={"video_youtube": Assignment(card="r9700", fallback="cpu"),
               "video_reel": Assignment(card="rx9070xt", fallback="cpu")},
        training_claim_file=tmp_path / "training.json",
        legacy_training_lock=tmp_path / "training.lock",
        lease_dir=tmp_path / "leases",
    )
    buses = {YOUTUBE_GPU: "0000:03:00.0", REEL_GPU: "0000:07:00.0"}
    devices = [Device(YOUTUBE_GPU, buses[YOUTUBE_GPU], total_mb=32768, temperature_c=40),
               Device(REEL_GPU, buses[REEL_GPU], total_mb=16384, temperature_c=40)]
    probes = []

    def list_devices():
        probes.append("synthetic")
        return devices

    engine = Scheduler(config, SimpleNamespace(list=list_devices), buses)
    monkeypatch.setattr(editor_video, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(editor_video, "load_config", lambda _: config)
    monkeypatch.setattr(editor_video, "read_calibration", lambda _: buses)
    monkeypatch.setattr(editor_video, "scheduler", lambda _: engine)
    return config, probes


def encode_test_graph(tmp_path, *, role="video_reel"):
    (tmp_path / "graph.txt").write_text("color=black:s=180x320:r=30[vout]", encoding="utf-8")
    return editor_video.encode_graph(
        root=tmp_path, work=tmp_path, inputs=["-nostdin"], graph_option="-/filter_complex",
        audio_options=["-an"], cpu_options=["-c:v", "libx264"],
        output_options=["-t", "1", "video.mp4"], encoder="vaapi", role=role, timeout=10,
    )


def test_capabilities_only_read_config_and_calibration(calibrated_scheduler, tmp_path):
    _, probes = calibrated_scheduler
    availability = editor_video.capability(tmp_path)
    assert availability["available"]
    assert availability["lanes"]["youtube"] == {"available": True, "card": "R9700"}
    assert availability["lanes"]["reel"] == {"available": True, "card": "RX 9070 XT"}
    assert probes == []
    assert editor_video.video_role("auto", portrait=False) == "video_youtube"
    assert editor_video.video_role("auto", portrait=True) == "video_reel"
    assert editor_video.video_role("youtube", portrait=True) == "video_youtube"


def test_vaapi_runs_only_on_calibrated_pci_lane_and_retries_cpu(calibrated_scheduler, monkeypatch, tmp_path):
    calls = []

    def simulated(argv, **kwargs):
        gpu = "h264_vaapi" in argv
        calls.append(gpu)
        if gpu:
            assert kwargs["pass_fds"]
            assert kwargs["env"]["SUTRAMOTION_GPU_UUID"] == REEL_GPU
            assert "vaapi=sutra:/dev/dri/by-path/pci-0000:07:00.0-render" in argv
            assert "graph-vaapi.txt" in argv and "[vhw]" in argv
            assert (tmp_path / "graph-vaapi.txt").read_text(encoding="utf-8").endswith("[vout]format=nv12,hwupload[vhw]")
        else:
            assert kwargs["env"]["SUTRAMOTION_DEVICE"] == "cpu"
            assert "graph.txt" in argv and "[vout]" in argv
            assert "-init_hw_device" not in argv
        return CompletedProcess(argv, int(gpu), "", "simulated hardware failure" if gpu else "")

    monkeypatch.setattr(gpu_scheduler, "run_process", simulated)
    result = encode_test_graph(tmp_path).report()
    assert calls == [True, False]
    assert result["encoder_fallback"] and result["gpu_uuid"] is None
    assert result["requested_encoder"] == "vaapi" and result["encoder"] == "libx264"
    assert "failed or revoked" in result["encoder_fallback_reason"]


def test_training_claim_falls_back_before_gpu_listing(calibrated_scheduler, monkeypatch, tmp_path):
    config, probes = calibrated_scheduler
    write_claim(config, [REEL_GPU], os.getpid())
    calls = []

    def simulated(argv, **kwargs):
        calls.append(argv)
        assert kwargs["env"]["SUTRAMOTION_DEVICE"] == "cpu"
        assert "h264_vaapi" not in argv
        return CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(gpu_scheduler, "run_process", simulated)
    result = encode_test_graph(tmp_path).report()
    assert result["encoder_fallback"] and result["encoder_role"] == "video_reel"
    assert len(calls) == 1 and probes == []


def test_vaapi_success_reports_only_the_granted_gpu(calibrated_scheduler, monkeypatch, tmp_path):
    def simulated(argv, **kwargs):
        assert kwargs["env"]["SUTRAMOTION_GPU_UUID"] == YOUTUBE_GPU
        assert "vaapi=sutra:/dev/dri/by-path/pci-0000:03:00.0-render" in argv
        return CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(gpu_scheduler, "run_process", simulated)
    result = encode_test_graph(tmp_path, role="video_youtube").report()
    assert result == {"backend": "ffmpeg-vaapi", "encoder": "h264_vaapi", "requested_encoder": "vaapi",
                      "encoder_role": "video_youtube", "gpu_uuid": YOUTUBE_GPU, "encoder_fallback": False,
                      "encoder_fallback_reason": None}


def test_cancelled_vaapi_job_never_renders_cpu(calibrated_scheduler, monkeypatch, tmp_path):
    def cancelled(*_args, **_kwargs):
        raise JobCancelled("job cancelled")

    monkeypatch.setattr(gpu_scheduler, "run_process", cancelled)
    monkeypatch.setattr(editor_video, "run_ffmpeg", lambda *_args, **_kwargs: pytest.fail("Cancellation retried on CPU"))
    with pytest.raises(JobCancelled):
        encode_test_graph(tmp_path)


@pytest.fixture
def video(tmp_path):
    source = tmp_path / "source.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=size=180x320:rate=30:duration=1", "-an",
                "-c:v", "libx264", "-threads", "1", str(source)], timeout=20)
    timeline = Timeline(profile=Profile(width=180, height=320))
    timeline.tracks[0].clips = [Clip(id="shot", asset_id="source", start_ms=0, source_out_ms=1000)]
    assets = {"source": {**media.inspect(source), "sha256": media.sha256(source)}}
    return (timeline, assets, lambda _: source)


@pytest.mark.slow
def test_unavailable_vaapi_fallback_is_playable_and_bypasses_cpu_cache(monkeypatch, tmp_path, video):
    monkeypatch.setattr(editor_video, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(editor_video, "scheduler", lambda _: pytest.fail("Non-Linux opened a GPU scheduler"))
    cache = tmp_path / "cache"
    first = render.render(*video, tmp_path / "cpu.mp4", cache, preview=False)
    rendered = render.render(*video, tmp_path / "fallback.mp4", cache, preview=False, root=tmp_path, encoder="vaapi")
    again = render.render(*video, tmp_path / "cached.mp4", cache, preview=False)
    assert again["cache_hit"] and again["cache_key"] == first["cache_key"]
    assert rendered["cache_key"] is None and not rendered["cache_hit"]
    assert rendered["full_decode"] and rendered["duration_ms"] == 1000
    assert rendered["backend"] == "ffmpeg-cpu" and rendered["encoder_role"] == "video_reel"
    assert rendered["encoder_fallback"] and "Linux scheduler" in rendered["encoder_fallback_reason"]


@pytest.mark.slow
def test_failed_vaapi_media_verification_renders_a_fresh_cpu_copy(monkeypatch, tmp_path, video):
    original = render.encode_graph
    calls = []

    def corrupt(**options):
        calls.append(options["encoder"])
        if options["encoder"] == "vaapi":
            (options["work"] / "video.mp4").write_bytes(b"corrupt simulated result")
            return editor_video.Encoding("vaapi", role="video_youtube", gpu_uuid=YOUTUBE_GPU)
        return original(**options)

    monkeypatch.setattr(render, "encode_graph", corrupt)
    result = render.render(*video, tmp_path / "repaired.mp4", tmp_path / "cache", preview=False,
                           root=tmp_path, encoder="vaapi", gpu_lane="youtube")
    assert calls == ["vaapi", "cpu"]
    assert result["backend"] == "ffmpeg-cpu" and result["full_decode"]
    assert result["encoder_fallback_reason"] == "Hardware output failed media verification."
