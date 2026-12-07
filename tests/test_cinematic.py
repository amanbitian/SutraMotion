from __future__ import annotations

import json
import os
import shutil
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from sutramotion.api.routes import cinematic
from sutramotion.gpu import gateway
from sutramotion.jobs.cancellation import JobCancelled, cancellable
from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.worker import run_loop
from sutramotion.models.project import ProviderRef
from sutramotion.services.cinematic import h3, production
from sutramotion.services.cinematic.contracts import Production, Shot, ShotPlan
from sutramotion.services.cinematic.scene_export import export_scene
from sutramotion.services.cinematic.staging import render_frame
from sutramotion.services.drafting import request_structured


def test_gateway_owns_llm_destination_and_attribution(monkeypatch):
    requests = []

    class Response:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self, _):
            return json.dumps(self.payload).encode()

    class Opener:
        def open(self, request, timeout):
            requests.append((request, timeout))
            if request.full_url.endswith("/api/health"):
                return Response({"service": "dual-gpu-studio", "network": {"bind_host": "127.0.0.1"}})
            return Response({"choices": [{"message": {"content": '{"shots":[{"title":"Moonrise"}]}'}}],
                             "dgpu_run_id": "test-run"})

    monkeypatch.setattr(gateway, "build_opener", lambda *_: Opener())
    monkeypatch.setenv("SUTRAMOTION_DUAL_GPU_URL", "http://127.0.0.1:8090/v1")
    monkeypatch.setenv("SUTRAMOTION_LLM_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("SUTRAMOTION_DUAL_GPU_LANE", "9070xt")
    old = ProviderRef(name="llm", base_url="http://127.0.0.1:1234/v1", model="cinematic")
    result = request_structured(old, [{"role": "user", "content": "An original shot"}], ShotPlan, role="director")
    assert ShotPlan.model_validate_json(result).shots[0].title == "Moonrise"
    assert [item[0].full_url for item in requests] == [
        "http://127.0.0.1:8090/api/health", "http://127.0.0.1:8090/v1/chat/completions",
    ]
    outgoing = requests[-1][0]
    assert outgoing.get_header("X-dgpu-project") == "SutraMotion"
    assert outgoing.get_header("X-dgpu-no-history") == "true"
    assert outgoing.get_header("X-dgpu-target") == "9070xt"
    assert json.loads(outgoing.data)["response_format"]["type"] == "json_schema"


def test_gateway_rejects_direct_llm_service_before_post(monkeypatch):
    calls = []

    def request(path, *_args, **_kwargs):
        calls.append(path)
        return {"service": "ollama"}

    monkeypatch.setattr(gateway, "_request", request)
    with pytest.raises(RuntimeError, match="not the Dual GPU Studio gateway"):
        gateway.completion({"model": "test"}, timeout=1, role="test")
    assert calls == ["/api/health"]


def test_h3_graph_requires_reference_and_prompt_to_reach_output(tmp_path, monkeypatch):
    source = tmp_path / "graph.json"
    graph = {
        "guide_node": "1", "text_node": "2", "output_node": "4",
        "prompt": {
            "1": {"class_type": "LoadVideo", "inputs": {"file": "placeholder.mp4"}},
            "2": {"class_type": "CLIPTextEncode", "inputs": {"text": ""}},
            "3": {"class_type": "H3Conditioning", "inputs": {"guide": ["1", 0], "prompt": ["2", 0]}},
            "4": {"class_type": "SaveVideo", "inputs": {"video": ["3", 0]}},
        },
    }
    source.write_text(json.dumps(graph), encoding="utf-8")
    monkeypatch.setenv("SUTRAMOTION_H3_WORKFLOW", str(source))
    assert h3.workflow() == graph
    graph["prompt"]["3"]["inputs"].pop("guide")
    source.write_text(json.dumps(graph), encoding="utf-8")
    with pytest.raises(ValueError, match="connected guide"):
        h3.workflow()


def test_h3_recognizes_active_tickets_and_completed_history(monkeypatch):
    states = {
        "/queue": {"queue_running": [[0, "running-id"]], "queue_pending": [[1, "queued-id"]]},
        "/history/completed-id": {"completed-id": {"outputs": {}}},
        "/history/failed-id": {"failed-id": {"status": {"status_str": "error"}}},
    }
    monkeypatch.setattr(h3, "_request", lambda path: json.dumps(states.get(path, {})).encode())
    assert h3.known_ticket("running-id") and h3.known_ticket("queued-id")
    assert h3.known_ticket("completed-id")
    assert not h3.known_ticket("lost-on-restart")
    assert not h3.known_ticket("failed-id")


def test_h3_download_is_streamed_and_bounded(monkeypatch):
    block = 1024**2
    content = b"v" * (2 * block + 3)
    reads = []

    class Response(BytesIO):
        def read(self, size):
            reads.append(size)
            return super().read(size)

    class Opener:
        def open(self, request, timeout):
            return Response(content)

    monkeypatch.setenv("SUTRAMOTION_COMFYUI_URL", "http://127.0.0.1:8188")
    monkeypatch.setattr(h3, "build_opener", lambda *_: Opener())
    target = BytesIO()
    h3._request("/view", limit=len(content), destination=target)
    assert target.getvalue() == content
    assert max(reads) == block and len(reads) >= 3
    with pytest.raises(RuntimeError, match="more data"):
        h3._request("/view", limit=len(content) - 1, destination=BytesIO())


def test_h3_cancels_only_its_own_prompt(tmp_path, monkeypatch):
    ticket = "9188e2d9-0aff-478a-8a22-3007d93e5f54"
    posts = []
    started = False

    def start(*_):
        nonlocal started
        started = True
        return ticket

    def post(path, payload, *, timeout):
        posts.append((path, payload, timeout))
        return {"cancelled": True}

    monkeypatch.setenv("SUTRAMOTION_COMFYUI_URL", "http://127.0.0.1:8188")
    monkeypatch.setattr(h3, "_start", start)
    monkeypatch.setattr(h3, "_post", post)
    monkeypatch.setattr(h3, "load_config", lambda _: SimpleNamespace(lease_dir=tmp_path / "leases"))
    monkeypatch.setattr(h3, "read_claim", lambda _: None)
    receipt = tmp_path / "render.json"
    with cancellable(lambda: started), pytest.raises(JobCancelled):
        h3.refine(tmp_path, {"output_node": "1"}, tmp_path / "guide.mp4", "", tmp_path / "result.mp4", receipt)
    assert posts == [(f"/api/jobs/{ticket}/cancel", {}, 3)]
    assert not receipt.exists()


def test_h3_reports_a_dropped_ticket_without_waiting_for_render_timeout(tmp_path, monkeypatch):
    clock = iter([0, 0, 1, 21])
    monkeypatch.setattr(h3, "monotonic", lambda: next(clock))
    monkeypatch.setattr(h3, "_request", lambda _: b"{}")
    receipt = tmp_path / "render.json"
    receipt.write_text("{}", encoding="utf-8")
    with pytest.raises(RuntimeError, match="lost the H3 render"):
        h3._wait_for_video("lost-on-restart", "1", tmp_path / "result.mp4", receipt)
    assert not receipt.exists()


def test_cinematic_artifact_reuses_hash_until_file_changes(tmp_path, monkeypatch):
    queue = JobQueue(tmp_path / "jobs.db")
    draft = Production(title="Cached export", shots=[Shot(title="Platform")])
    item = production.enqueue(tmp_path, queue, draft)
    queue.claim()
    queue.finish(item["job_id"], "completed")
    folder = production.directory(tmp_path, item["id"])
    folder.mkdir(parents=True)
    target = folder / "cinematic.mp4"
    target.write_bytes(b"original")
    digest = production.file_sha256(target)
    production.write_json(folder / "manifest.json", {"sha256": digest})
    hashes = []

    def measured_hash(path):
        hashes.append(path)
        return production.file_sha256(path)

    monkeypatch.setattr(cinematic, "file_sha256", measured_hash)
    for _ in range(2):
        response = cinematic.artifact(item["id"], "video", (tmp_path, queue))
        assert response.headers["ETag"] == f'"{digest}"'
    assert hashes == [target]
    original = target.stat()
    target.write_bytes(b"modified")
    os.utime(target, ns=(original.st_atime_ns, original.st_mtime_ns + 1_000_000_000))
    with pytest.raises(HTTPException) as rejected:
        cinematic.artifact(item["id"], "video", (tmp_path, queue))
    assert rejected.value.status_code == 404 and hashes == [target, target]


def test_frame_uses_camera_and_actor_motion():
    shot = Shot(title="Cross the station", setting="station", camera="tracking")
    initial = render_frame(shot, "dusk", (384, 216), 0)
    later = render_frame(shot, "dusk", (384, 216), 2)
    orbit = render_frame(shot.model_copy(update={"camera": "orbit"}), "dusk", (384, 216), 2)
    assert initial.size == later.size == orbit.size == (384, 216)
    assert initial.tobytes() != later.tobytes() != orbit.tobytes()


def test_gltf_includes_camera_and_actor_animation(tmp_path):
    output = tmp_path / "scene.gltf"
    export_scene(Shot(title="Orbit", camera="orbit", cast=["amber", "teal"]), "dusk", (768, 432), output)
    scene = json.loads(output.read_text(encoding="utf-8"))
    animated = {channel["target"]["node"] for channel in scene["animations"][0]["channels"]}
    assert {i for i, node in enumerate(scene["nodes"]) if node["name"].startswith(("Amber", "Teal", "Camera"))} == animated
    clock = scene["accessors"][scene["animations"][0]["samplers"][0]["input"]]
    assert clock["min"] == [0] and clock["max"] == [4]


def test_director_respects_selected_shot_count_and_duration(tmp_path, monkeypatch):
    request = Production(title="Crossing", brief="Amber crosses the set", director_shots=1, director_seconds=4)
    other_duration = Shot(title="The crossing", seconds=8).model_dump()
    replies = iter([[other_duration, other_duration], [other_duration]])

    def direct(*_, schema_document, **__):
        bounds = schema_document["properties"]["shots"]
        assert bounds["minItems"] == bounds["maxItems"] == 1
        return json.dumps({"shots": next(replies)})

    monkeypatch.setattr(production, "request_structured", direct)
    planned = production.storyboard(tmp_path, tmp_path, request)
    assert len(planned.shots) == 1 and planned.shots[0].seconds == 4


@pytest.mark.slow
@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg tools unavailable")
def test_cinematic_export_and_shot_reuse(tmp_path):
    queue = JobQueue(tmp_path / "jobs.db")
    draft = Production(title="Pilot", format="portrait", shots=[
        Shot(title="The wave", camera="orbit", action="wave", cast=["amber", "teal"]),
    ])
    first = production.enqueue(tmp_path, queue, draft)

    def render():
        run_loop(queue, lambda job: production.run_production(tmp_path, queue, job),
                 stop=lambda: not any(job["state"] == "queued" for job in queue.list()))

    render()
    folder = production.directory(tmp_path, first["id"])
    assert production.projects(queue, first["id"])[0]["state"] == "completed"
    manifest = production.read_json(folder / "manifest.json")
    asset = folder / "cinematic.mp4"
    assert manifest["sha256"] == production.file_sha256(asset)
    assert (manifest["size"], manifest["fps"], manifest["seconds"]) == ([432, 768], 24, 4)
    key = manifest["shots"][0]["guide"]
    cached = Path(tmp_path) / "data" / "cinematic" / "cache" / "guide" / key[:2] / key / "shot.mp4"
    assert cached.with_name("scene.gltf").is_file()
    modified = cached.stat().st_mtime_ns
    second = production.enqueue(tmp_path, queue, draft.model_copy(update={"title": "Preview revision"}))
    render()
    assert production.projects(queue, second["id"])[0]["state"] == "completed"
    assert cached.stat().st_mtime_ns == modified


@pytest.mark.slow
@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg tools unavailable")
def test_cinematic_h3_assembly_keeps_audio_on_the_video_clock(tmp_path, monkeypatch):
    cache = production.Cache(tmp_path / "data/cinematic/cache")
    shot_key = "a" * 64
    clip = cache.entry("h3", shot_key) / "shot.mp4"
    clip.parent.mkdir(parents=True)
    production.run_ffmpeg([
        "-f", "lavfi", "-i", "color=size=768x432:rate=24:duration=4",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=4",
        "-c:v", "libx264", "-threads", "2", "-c:a", "aac", "-ac", "2", str(clip),
    ])
    monkeypatch.setenv("SUTRAMOTION_COMFYUI_URL", "http://127.0.0.1:8188")
    monkeypatch.setattr(production, "playblast", lambda *_: shot_key)
    monkeypatch.setattr(production, "refinement", lambda *_: shot_key)
    queue = JobQueue(tmp_path / "jobs.db")
    draft = Production(title="H3 sequence", output="h3", shots=[Shot(title=f"Shot {i}") for i in range(6)])
    item = production.enqueue(tmp_path, queue, draft)
    production.run_production(tmp_path, queue, queue.claim())
    final = production.directory(tmp_path, item["id"]) / "cinematic.mp4"
    streams = production.probe(final)["streams"]
    assert [stream["codec_type"] for stream in streams] == ["video", "audio"]
    assert [float(stream["duration"]) for stream in streams] == pytest.approx([24, 24], abs=.001)
