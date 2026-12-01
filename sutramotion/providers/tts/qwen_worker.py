"""Qwen3-TTS entry point for the isolated provider environment."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def main() -> None:
    import soundfile as sf
    import torch
    from qwen_tts import Qwen3TTSModel

    model, reference, transcript, output, text = sys.argv[1:]
    torch.set_num_threads(2)
    device = "cuda:0" if os.environ.get("SUTRAMOTION_DEVICE") == "gpu" else "cpu"
    dtype = torch.float32 if device == "cpu" else torch.bfloat16
    engine = Qwen3TTSModel.from_pretrained(model, device_map=device, dtype=dtype,
                                          attn_implementation="eager")
    audio, rate = engine.generate_voice_clone(
        text=text, language="English", ref_audio=reference,
        ref_text=Path(transcript).read_text(encoding="utf-8").strip(),
    )
    sf.write(output, audio[0], rate)


if __name__ == "__main__":
    main()
