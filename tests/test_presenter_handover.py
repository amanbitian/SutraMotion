from sutramotion.gpu import gateway, handover
from sutramotion.services import presenter_editor


def fake_gateway(monkeypatch, serving="Qwen4", profile=None):
    calls = []

    def request(path, timeout, *, payload=None, role="studio", url=None, method=None):
        calls.append((method or ("POST" if payload is not None else "GET"), path, payload))
        if path == "/api/status":
            servers = [{"lane_keys": ["r9700"], "alive": True, "model": serving, "context_window": 32768,
                        "inflight": 0}] if serving else []
            return {"servers": servers, "profile": profile}
        if path == "/api/leases":
            return {"id": "lease-1", "token": "secret"}
        return {}

    monkeypatch.setattr(gateway, "_request", request)
    monkeypatch.setattr(handover, "TTL", 3000.0)
    return calls


def steps(calls):
    return [(method, path) for method, path, _ in calls if path != "/api/status"]


def test_a_job_borrows_the_lane_once_and_reloads_the_chat_model(monkeypatch):
    calls = fake_gateway(monkeypatch)
    with handover.keep():
        for _ in range(3):  # Three scenes: voice and lip-sync each borrow the lane.
            with handover.borrowed("r9700"):
                assert handover.holds("r9700")
        assert handover.holds("r9700")
    assert not handover.holds("r9700")
    assert steps(calls) == [("POST", "/api/unload"), ("POST", "/api/leases"),
                            ("DELETE", "/api/leases/lease-1"), ("POST", "/api/deploy")]
    unload = next(payload for _, path, payload in calls if path == "/api/unload")
    assert unload == {"lane": "r9700", "model": "Qwen4"}  # Only if Qwen4 still serves the lane.
    reload = next(payload for _, path, payload in calls if path == "/api/deploy")
    # Back in coding-agent mode; the old deploy_lane route could not ask for reasoning budget -1.
    assert reload == {"mode": "single_gpu", "workload_kind": "coding_agent",
                      "model": {"model": "Qwen4", "lane": "r9700", "context_window": 32768, "reasoning_budget": -1}}


def test_outside_a_job_the_lane_is_returned_after_each_use(monkeypatch):
    calls = fake_gateway(monkeypatch, serving=None)
    with handover.borrowed("r9700"):
        pass
    with handover.borrowed("r9700"):
        pass
    # Nothing was loaded there, so nothing is unloaded or reloaded.
    assert steps(calls) == [("POST", "/api/leases"), ("DELETE", "/api/leases/lease-1")] * 2


def test_reload_uses_the_original_catalog_selector_from_status(monkeypatch):
    source = "lmstudio:example/Qwen4.gguf"
    calls = fake_gateway(monkeypatch, profile={"model": {"lane": "r9700", "model": source}})
    with handover.keep(), handover.borrowed("r9700"):
        pass
    assert ("GET", "/api/bootstrap") not in steps(calls)
    assert next(payload["model"]["model"] for _, path, payload in calls if path == "/api/deploy") == source


def test_a_failed_job_still_gives_the_lane_back(monkeypatch):
    calls = fake_gateway(monkeypatch)
    try:
        with handover.keep(), handover.borrowed("r9700"):
            raise RuntimeError("MuseTalk failed")
    except RuntimeError:
        pass
    assert ("POST", "/api/deploy") in steps(calls) and not handover.holds("r9700")


def test_scenes_without_a_local_voice_are_refused_before_rendering(monkeypatch):
    from sutramotion.providers.tts import espeak

    monkeypatch.setattr(espeak, "executable", lambda: None)
    german = presenter_editor.Scene(presenter="a" * 32, text="Hallo zusammen", language="de")
    hindi = presenter_editor.Scene(presenter="a" * 32, text="Namaste", language="hi")
    cloned = presenter_editor.Scene(presenter="a" * 32, voice="b" * 32, text="Hallo", language="de")
    assert presenter_editor.stock_voice_missing(german)
    assert not presenter_editor.stock_voice_missing(hindi)
    assert not presenter_editor.stock_voice_missing(cloned)
