from __future__ import annotations
import shutil
from tempfile import TemporaryDirectory
from pathlib import Path
from sutramotion.engine.hashing import file_sha256,sha256_text

ROLES=("video","captions","cover","manifest_public")
def bundle_id(files:dict[str,Path])->str:
    roles = (*ROLES, *(role for role in ("captions_vtt", "chapters") if role in files))
    if set(files) != set(roles):
        raise ValueError(f"bundle must contain exactly {roles}")
    return sha256_text("\n".join(f"{role}:{file_sha256(files[role])}" for role in roles))

def publish_bundle(files: dict[str, Path], target: Path, *, expected_id: str | None = None) -> Path:
    if target.exists():
        raise ValueError("a bundle is already published at this destination")
    if len({path.name for path in files.values()}) != len(files):
        raise ValueError("published files must have unique names")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".publish-", dir=target.parent) as directory:
        staged = Path(directory) / "bundle"
        staged.mkdir()
        copied = {role: staged / path.name for role, path in files.items()}
        for role, path in files.items():
            shutil.copy2(path, copied[role])
        if expected_id is not None and bundle_id(copied) != expected_id:
            raise ValueError("bundle files changed while publishing")
        lines = [f"{file_sha256(path)}  {path.name}" for path in copied.values()]
        (staged / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
        try:
            staged.rename(target)
        except FileExistsError as exc:
            raise ValueError("a bundle is already published at this destination") from exc
    return target
