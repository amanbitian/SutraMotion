from __future__ import annotations

import sys


def main() -> None:
    import soundfile as sf
    import torch
    from chatterbox.tts import ChatterboxTTS

    model, output, text = sys.argv[1:]
    torch.set_num_threads(2)
    engine = ChatterboxTTS.from_local(model, device="cpu")
    sf.write(output, engine.generate(text).squeeze().cpu().numpy(), engine.sr)


if __name__ == "__main__":
    main()
