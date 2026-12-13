import pytest

from sutramotion.gpu import gateway, model_contract

MODEL = "Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002"
SOURCE = "lmstudio:unsloth/Qwen4-35B-A3B-GGUF/" + MODEL + ".gguf"


def server(budget=-1, mode="auto", model=MODEL, context=32768, pid=1):
    return {"model": model, "alive": True, "lane_keys": ["r9700"], "context_window": context,
            "reasoning_budget": budget, "reasoning_mode": mode, "pid": pid, "inflight": 0}


class Studio:
    """A fake Dual GPU Studio: /api/deploy replaces what is loaded; chat is refused unless budget is -1."""

    def __init__(self, loaded=None, holder=None):
        self.loaded, self.holder, self.calls = loaded, holder, []

    def request(self, path, timeout, *, payload=None, role="studio", url=None, method=None):
        self.calls.append((path, payload))
        if path == "/api/status":
            return {"servers": [self.loaded] if self.loaded else []}
        if path == "/api/bootstrap":
            return {"catalog": {"models": [{"id": SOURCE, "name": MODEL}], "lanes": [{"key": "r9700", "auto_use": True}]}}
        if path == "/api/leases":
            return {"lane_holders": {"r9700": self.holder} if self.holder else {}}
        if path == "/api/deploy":
            spec = payload["model"]
            self.loaded = server(spec["reasoning_budget"], "auto", MODEL, spec["context_window"], pid=2)
            return {}
        if path == "/chat/completions":
            if self.loaded["reasoning_budget"] != -1:
                raise RuntimeError("Dual GPU Studio rejected the writer request (HTTP 400). Reload this model in Coding agent mode.")
            return {"choices": [{"message": {"content": "OK"}}]}
        raise AssertionError(path)

    def deploys(self):
        return [payload for path, payload in self.calls if path == "/api/deploy"]


@pytest.fixture
def studio(monkeypatch, tmp_path):
    def install(loaded=None, holder=None):
        fake = Studio(loaded, holder)
        monkeypatch.setattr(gateway, "_request", fake.request)
        monkeypatch.setattr(gateway, "_confirm_gateway", lambda role: None)
        return fake
    monkeypatch.setattr(gateway, "SETTINGS", tmp_path / "llm.json")
    monkeypatch.delenv("SUTRAMOTION_LLM_MODEL", raising=False)
    monkeypatch.delenv("SUTRAMOTION_DUAL_GPU_LANE", raising=False)
    monkeypatch.setattr(model_contract, "_verified", set())
    monkeypatch.setattr(model_contract.time, "sleep", lambda seconds: None)
    return install


def test_a_matching_model_is_not_reloaded(studio):
    fake = studio(server())
    report = model_contract.ensure_loaded()
    assert report.ok and fake.deploys() == []


def test_a_wrong_budget_is_redeployed_in_coding_agent_mode(studio):
    fake = studio(server(budget=0, mode="off"))
    assert any("budget is 0" in line for line in model_contract.inspect().mismatches)
    model_contract.ensure_loaded()
    assert fake.deploys() == [{"mode": "single_gpu", "workload_kind": "coding_agent",
                               "model": {"model": SOURCE, "lane": "r9700", "context_window": 32768, "reasoning_budget": -1}}]


def test_nothing_loaded_loads_the_saved_choice_and_keeps_a_bigger_window(studio):
    gateway.save("", "Other-Model")
    fake = studio(server(model="Other-Model", budget=-1, context=65536))
    fake.loaded = None
    report = model_contract.inspect()
    assert "Other-Model is not loaded" in report.mismatches[0]
    assert model_contract.contract().model == "Other-Model"


def test_a_rejected_probe_gives_a_plain_error(studio, monkeypatch):
    fake = studio(server())
    monkeypatch.setattr(fake, "request", fake.request)

    def refuse(path, timeout, **kwargs):
        if path == "/chat/completions":
            raise RuntimeError("Dual GPU Studio rejected the writer request (HTTP 400). Reload this model in Coding agent mode (reasoning auto, budget -1)")
        return Studio.request(fake, path, timeout, **kwargs)
    monkeypatch.setattr(gateway, "_request", refuse)
    with pytest.raises(RuntimeError, match="Reload it in Coding agent mode"):
        model_contract.ensure_loaded()


def test_a_presenter_lease_is_waited_for(studio, monkeypatch):
    fake = studio(server(budget=0, mode="off"), holder={"holder": "sutramotion-presenter", "lease_id": "abc"})
    waits = []
    monkeypatch.setattr(model_contract.time, "sleep", lambda seconds: waits.append(seconds) or setattr(fake, "holder", None))
    model_contract.ensure_loaded()
    assert waits and fake.deploys()


def test_a_lane_that_stays_leased_fails_without_loading(studio, monkeypatch):
    fake = studio(server(budget=0, mode="off"), holder={"holder": "sutramotion-presenter", "lease_id": "abc"})
    monkeypatch.setattr(model_contract, "LANE_WAIT_SECONDS", -1)
    with pytest.raises(RuntimeError, match="still in use by sutramotion-presenter"):
        model_contract.ensure_loaded()
    assert fake.deploys() == []


def test_the_gateways_reason_is_in_every_rejection(monkeypatch):
    import io
    import json
    from urllib.error import HTTPError

    body = io.BytesIO(json.dumps({"error": "Reload this model in Coding agent mode"}).encode())

    class Opener:
        def open(self, request, timeout=0):
            raise HTTPError("http://x", 400, "Bad", {}, body)

    monkeypatch.setattr(gateway, "build_opener", lambda *handlers: Opener())
    with pytest.raises(RuntimeError, match=r"writer request \(HTTP 400\)\. Reload this model in Coding agent mode"):
        gateway._request("/chat/completions", 5, payload={}, role="writer", url="http://127.0.0.1:8090/v1")
