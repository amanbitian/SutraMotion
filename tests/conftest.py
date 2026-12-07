import pytest

from sutramotion.gpu import gateway


@pytest.fixture(autouse=True)
def unsaved_model_choice(tmp_path_factory, monkeypatch):
    # Tests must not read the model chosen in this checkout's studio.
    monkeypatch.setattr(gateway, "SETTINGS", tmp_path_factory.mktemp("llm") / "llm.json")
