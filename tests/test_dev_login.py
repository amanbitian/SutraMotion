from contextlib import closing

import pytest
import typer
from fastapi.testclient import TestClient

from sutramotion import cli
from sutramotion.api import app as api_app
from sutramotion.api.auth import NO_LOGIN_ENV


@pytest.fixture
def studio_db(tmp_path, monkeypatch):
    monkeypatch.setattr(api_app, "DB", tmp_path / "studio.db")
    monkeypatch.setenv(NO_LOGIN_ENV, "")
    monkeypatch.setattr(cli.uvicorn, "run", lambda *args, **kwargs: None)


def local_client(host="127.0.0.1", peer="127.0.0.1"):
    return TestClient(api_app.app, base_url=f"http://{host}:8420", client=(peer, 50000))


def test_local_serve_needs_no_sign_in(studio_db):
    cli.serve()
    client = local_client()
    me = client.get("/api/me").json()
    assert (me["role"], me["no_login"]) == ("owner", True)
    idea = {"title": "A first idea"}
    # A change still needs the page's token, which another website cannot read.
    assert client.post("/api/ideas", json=idea).status_code == 403
    assert client.post("/api/ideas", json=idea, headers={"X-SutraMotion": me["csrf_token"]}).status_code == 201
    with closing(api_app.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1


@pytest.mark.parametrize("host,peer", [("studio.example", "127.0.0.1"), ("127.0.0.1", "192.168.1.20")])
def test_other_names_and_computers_must_sign_in(studio_db, host, peer):
    cli.serve()
    assert local_client(host, peer).get("/api/me").status_code == 401


def test_login_and_lan_ask_for_a_sign_in(studio_db):
    cli.serve()
    assert local_client().get("/api/me").status_code == 200  # This adds the account that cannot sign in.
    cli.serve(login=True)
    assert local_client().get("/api/me").status_code == 401
    with pytest.raises(typer.BadParameter, match="owner account"):
        cli.serve(lan=True)
    refused = local_client().post("/api/login", json={"username": "Local dev", "password": "!"})
    assert refused.status_code == 401
