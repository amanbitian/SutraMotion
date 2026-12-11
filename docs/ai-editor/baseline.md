# Editor baseline

The Windows checkout started clean on `main` at `1d02af4b5fad4e873d5e808ee10bfb4fa613db1d`. The existing studio uses FastAPI, SQLite WAL, a shared CLI worker, and vanilla browser assets.

| Area | Source-confirmed baseline |
| --- | --- |
| Presenter footage and editing | `services/footage.py` limits its presenter workflow to 36 MiB and a 120-second preparation window. `api/routes/presenter_editor.py` owns the existing presenter routes. |
| Rendering | Existing explainers, Story Studio, Cinematic, Three.js and Programmable Motion have their own entry points and worker handlers. Shared FFmpeg and process cancellation live under `media/` and `jobs/`. |
| Local AI | `gpu/gateway.py` owns local model selection, requests and token attribution. `services/drafting.py` already supplies JSON-schema completions. `services/whisper_transcribe.py` is a local CPU worker for faster-whisper. |
| Safety and persistence | `api/auth.py` provides loopback-only development access, session roles and CSRF. `jobs/queue.py` provides atomic enqueue, claim, cancel and restart recovery. The GPU scheduler and training lanes are separate. |
| Host tooling | Python 3.12, FFmpeg/FFprobe 9.1 full build for Windows, Node 26.12.1, and an existing `.venv-win`. |

Global `python -m pytest -q` failed baseline collection with 15 errors. Global Python lacks `ruamel.yaml`, and default discovery finds a duplicate test under a local ignored backup. Run the project test tree with `.venv-win/Scripts/python.exe -m pytest -q tests` on this checkout. See [verification](verification.md) for the baseline comparison and later results.
