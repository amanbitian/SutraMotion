"""Isolated CPU Kokoro worker; invoked with its own Python environment."""
from __future__ import annotations

import sys
from pathlib import Path


def main() -> None:
    import numpy as np
    import soundfile as sf
    import torch
    from kokoro import KModel, KPipeline

    model_dir, voice, output, text = sys.argv[1:]
    root = Path(model_dir)
    voice_path = root / "voices" / f"{voice}.pt"
    if not voice_path.is_file() or not voice.replace("_", "").isalnum():
        raise ValueError("Kokoro voice is unavailable")
    torch.set_num_threads(2)
    model = KModel(repo_id="hexgrad/Kokoro-82M", config=str(root / "config.json"), model=str(root / "kokoro-v1_0.pth"))
    model = model.to("cpu").eval()
    pipeline = KPipeline(lang_code=voice[0], repo_id="hexgrad/Kokoro-82M", model=model, device="cpu")
    voice_data = torch.load(voice_path, map_location="cpu", weights_only=True)
    chunks = [result.audio.numpy() for result in pipeline(text, voice=voice_data) if result.audio is not None]
    if not chunks:
        raise RuntimeError("Kokoro returned no audio")
    sf.write(output, np.concatenate(chunks), 24000)


if __name__ == "__main__":
    main()
