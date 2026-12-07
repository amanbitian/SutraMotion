"""Queue pipeline for a spoken, lip-synchronized presenter clip."""
from __future__ import annotations

import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from sutramotion.jobs.worker import stage
from sutramotion.services.presenter_composition import output_path
from sutramotion.services.presenter_profiles import clone_database, presenter_reference, voice_reference


def versions(db_path: Path, voice: str | None, presenter: str | None) -> dict:
    selected = {}
    if voice:
        selected["voice_version"] = (voice, voice_reference(clone_database(), voice)["version_id"])
    if presenter:
        selected["presenter_version"] = (presenter, presenter_reference(clone_database(), presenter)["version_id"])
    with closing(sqlite3.connect(db_path)) as db:
        for profile, version in selected.values():
            if not db.execute("SELECT 1 FROM presenter_consents WHERE profile_id=? AND version_id=?", (profile, version)).fetchone():
                raise ValueError("Record consent for the active voice and presenter profile versions before generating")
    return {key: version for key, (_, version) in selected.items()}


def run(root: Path, queue, job: dict, request: dict) -> None:
    from sutramotion.providers.tts import voxcpm
    from sutramotion.providers.presenter import musetalk

    current = versions(queue.db_path, request["voice"], request["presenter"])
    if current != {"voice_version": request["voice_version"], "presenter_version": request["presenter_version"]}:
        raise ValueError("A selected profile changed after this job was queued; review and submit it again")
    output = output_path(root, job["id"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="presenter-job-", dir=output.parent) as folder:
        audio, video = Path(folder) / "speech.wav", Path(folder) / "presenter.mp4"
        with stage(queue, job["id"], "Generate cloned narration"):
            voxcpm.synthesize(root / "projects", request["text"], audio, {"voice": request["voice"]},
                              db_path=queue.db_path, expected_version=current["voice_version"])
        with stage(queue, job["id"], "Synchronize presenter"):
            if versions(queue.db_path, request["voice"], request["presenter"]) != current:
                raise ValueError("A selected profile changed during generation; submit the job again")
            musetalk.render(request["presenter"], audio, video, expected_version=current["presenter_version"])
        video.replace(output)
