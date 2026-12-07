"""Isolated CPU Kokoro worker; invoked with its own Python environment.

``<model> <voice> <output> <text>`` speaks one line. ``<model> <voice> --serve`` stays loaded and speaks one
JSON request ``{"text", "output"}`` per input line, answering each with a JSON line.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def load(model_dir: str, voice: str):
    import numpy as np
    import soundfile as sf
    import torch
    from kokoro import KModel, KPipeline

    root = Path(model_dir)
    voice_path = root / "voices" / f"{voice}.pt"
    if not voice_path.is_file() or not voice.replace("_", "").isalnum():
        raise ValueError("Kokoro voice is unavailable")
    torch.set_num_threads(2)
    model = KModel(repo_id="hexgrad/Kokoro-82M", config=str(root / "config.json"), model=str(root / "kokoro-v1_0.pth"))
    model = model.to("cpu").eval()
    pipeline = KPipeline(lang_code=voice[0], repo_id="hexgrad/Kokoro-82M", model=model, device="cpu")
    voice_data = torch.load(voice_path, map_location="cpu", weights_only=True)

    def speak(text: str, output: str) -> None:
        chunks, words, offset = [], [], 0.0
        for result in pipeline(text, voice=voice_data):
            if result.audio is None:
                continue
            chunks.append(result.audio.numpy())
            words.extend(word_times(result.tokens or [], offset))
            offset += len(chunks[-1]) / 24000
        if not chunks:
            raise RuntimeError("Kokoro returned no audio")
        sf.write(output, np.concatenate(chunks), 24000)
        # When each word is said, so that captions and diagrams can follow the voice.
        Path(output + ".words.json").write_text(json.dumps(words), encoding="utf-8")

    return speak


def word_times(tokens: list, offset: float) -> list[list]:
    """Join Kokoro's tokens into ``[word, start, end]``; a space ends a word."""
    words, text, start, end = [], "", None, None
    heard = offset
    for index, token in enumerate(tokens):
        text += token.text
        if token.start_ts is not None and token.end_ts is not None:
            start = offset + token.start_ts if start is None else start
            end = offset + token.end_ts
        if token.whitespace or index == len(tokens) - 1:
            # A silent mark such as a dash still counts as a written word, at the moment the one before ended.
            start, end = (heard, heard) if start is None else (start, end)
            heard = end
            words.append([text, round(start, 3), round(end, 3)])
            text, start, end = "", None, None
    return words


def main() -> None:
    if sys.argv[3:] != ["--serve"]:
        model_dir, voice, output, text = sys.argv[1:]
        load(model_dir, voice)(text, output)
        return
    replies, sys.stdout = sys.stdout, sys.stderr  # Library messages must not mix with the replies.
    speak = load(sys.argv[1], sys.argv[2])
    for line in sys.stdin:
        try:
            request = json.loads(line)
            speak(request["text"], request["output"])
            reply = {"ok": True}
        except Exception as exc:  # Report this line's failure and keep serving.
            reply = {"ok": False, "error": str(exc)[:1000]}
        print(json.dumps(reply), file=replies, flush=True)


if __name__ == "__main__":
    main()
