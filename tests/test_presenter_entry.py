import subprocess
import sys
from pathlib import Path


def test_musetalk_entry_imports_the_repository_package_not_sutramotions_adapter(tmp_path):
    """muse_entry.py sits beside SutraMotion's musetalk.py; the MuseTalk repository's package must win."""
    repo = tmp_path / "repo"
    (repo / "musetalk/utils/face_parsing").mkdir(parents=True)
    for folder in ("musetalk", "musetalk/utils", "musetalk/utils/face_parsing"):
        (repo / folder / "__init__.py").write_text("")
    (repo / "musetalk/utils/face_parsing/resnet.py").write_text("class Resnet18:\n    pass\n")
    (repo / "scripts").mkdir()
    (repo / "scripts/__init__.py").write_text("")
    (repo / "scripts/inference.py").write_text("print('upstream inference ran')\n")
    entry = Path(__file__).parents[1] / "sutramotion/providers/presenter/muse_entry.py"
    work = tmp_path / "work"  # As in a real render: a scratch folder, with the repository on PYTHONPATH.
    work.mkdir()
    result = subprocess.run([sys.executable, str(entry)], cwd=work, capture_output=True, text=True,
                            env={"PYTHONPATH": str(repo), "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")})
    assert result.returncode == 0, result.stderr
    assert "upstream inference ran" in result.stdout
