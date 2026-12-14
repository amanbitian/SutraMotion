"""Publish local gallery media from verified executable editing-skill exports."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "sutramotion/services/ai_editor/editing-skills.json"
PUBLIC = "/web/assets/gallery/v1/editing-skills"


def ffmpeg(*arguments: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *arguments], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path, help="Directory containing each skill's proof.mp4 and report.json")
    args = parser.parse_args()
    registry = json.loads(MANIFEST.read_text(encoding="utf-8"))
    sources = []
    for entry in registry:
        ref = entry["ref"]
        folder = args.evidence / ref["id"]
        report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
        if report["skill"] != ref or report["technical"]["output"] != "verified" or not report["proof"]:
            raise ValueError(f"No verified proof for {ref['id']} at {ref['version']}")
        sources.append((entry, folder / "proof.mp4", report["backend"]))

    destination = ROOT / PUBLIC.lstrip("/")
    destination.mkdir(parents=True, exist_ok=True)
    for entry, proof, backend in sources:
        identifier = entry["ref"]["id"]
        cover = destination / f"{identifier}.webp"
        motion = destination / f"{identifier}.mp4"
        filters = "scale=320:-2:flags=lanczos"
        ffmpeg("-ss", "0.85", "-i", str(proof), "-vf", filters, "-frames:v", "1", "-c:v", "libwebp",
               "-quality", "80", str(cover))
        ffmpeg("-i", str(proof), "-t", "2.8", "-an", "-vf", filters, "-c:v", "libx264", "-crf", "25",
               "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(motion))
        entry.update(thumbnail=f"{PUBLIC}/{cover.name}", motion_preview=f"{PUBLIC}/{motion.name}",
                     preview_label=f"Verified {'HyperFrames' if backend == 'hyperframes' else 'FFmpeg'} example · original synthetic inputs")

    MANIFEST.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
