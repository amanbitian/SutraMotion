from io import BytesIO
import json

import pytest
from fastapi.testclient import TestClient

from sutramotion.api import app as api_app
from sutramotion.api.auth import NO_LOGIN_ENV
from sutramotion.gpu import gateway
from sutramotion.models.project import ProviderRef

LISTING = [
    {"id": "r9700"},
    {"id": "small", "loaded": True},
    {"id": "large", "loaded": False},
    {"id": "whisper-small", "loaded": False},
]


class Gateway:
    def __init__(self):
        self.urls = []

    def open(self, request, timeout):
        self.urls.append(request.full_url)
        if request.full_url.endswith("/api/health"):
            body = {"service": "dual-gpu-studio", "network": {"bind_host": "127.0.0.1"}}
        else:
            body = {"data": LISTING}
        return BytesIO(json.dumps(body).encode())


@pytest.fixture
def studio(tmp_path, monkeypatch):
    fake = Gateway()
    monkeypatch.setattr(gateway, "build_opener", lambda *_: fake)
    monkeypatch.setattr(api_app, "DB", tmp_path / "studio.db")
    monkeypatch.setenv(NO_LOGIN_ENV, "1")
    for name in ("SUTRAMOTION_LLM_MODEL", "SUTRAMOTION_DUAL_GPU_URL", "SUTRAMOTION_STORY_CRITIC_MODEL"):
        monkeypatch.delenv(name, raising=False)
    client = TestClient(api_app.app, base_url="http://127.0.0.1:8420", client=("127.0.0.1", 50000))
    client.headers["X-SutraMotion"] = client.get("/api/me").json()["csrf_token"]
    return client, fake


def test_chosen_model_and_address_are_used(studio):
    client, fake = studio
    listed = client.get("/api/llm").json()
    assert listed["connected"] and listed["model"] == gateway.DEFAULT_MODEL
    assert gateway.provider().model == gateway.DEFAULT_MODEL
    assert listed["models"] == [{"id": "small", "loaded": True}, {"id": "large", "loaded": False}]

    saved = client.put("/api/llm", json={"url": "http://127.0.0.1:9000", "model": "large"}).json()
    assert (saved["url"], saved["model"]) == ("http://127.0.0.1:9000/v1", "large")
    assert fake.urls[-1] == "http://127.0.0.1:9000/v1/models"
    assert gateway.provider().model == "large"
    assert gateway.provider(ProviderRef(name="llm", model="pinned")).model == "pinned"


def test_studio_choice_beats_the_general_setting_but_not_a_job_setting(studio, monkeypatch):
    monkeypatch.setenv("SUTRAMOTION_LLM_MODEL", "general")
    monkeypatch.setenv("SUTRAMOTION_STORY_CRITIC_MODEL", "critic")
    assert gateway.provider().model == "general"
    gateway.save("", "large")
    assert gateway.provider().model == "large"
    assert gateway.provider(model_env="SUTRAMOTION_STORY_CRITIC_MODEL").model == "critic"


def test_only_a_gateway_on_this_computer_can_be_chosen(studio):
    client, _ = studio
    reply = client.put("/api/llm", json={"url": "http://models.example:8090/v1", "model": "large"})
    assert reply.status_code == 422
    assert gateway.saved() == {}
