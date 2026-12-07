"""CPU worker entry point for the installed faster-whisper environment."""
from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> None:
    import soundfile as sf
    from faster_whisper import WhisperModel
    from scipy.signal import resample_poly

    checkpoint, audio, output = map(Path, sys.argv[1:4])
    language = sys.argv[4] if len(sys.argv) > 4 else "en"
    model = WhisperModel(str(checkpoint), device="cpu", compute_type="int8", cpu_threads=3, local_files_only=True)
    signal, rate = sf.read(audio, dtype="float32")
    if rate != 48000 or signal.ndim != 1:
        raise ValueError("Expected mono 48 kHz footage audio")
    speech = resample_poly(signal, up=1, down=3)
    segments, _ = model.transcribe(speech, language=None if language == "auto" else language,
                                   beam_size=3, vad_filter=True, word_timestamps=True)
    clips = []
    def finish(words: list[dict]) -> None:
        if words:
            start = max(words[0]["start"], clips[-1]["end"] if clips else 0)
            end = max(start + 1, words[-1]["end"])
            clips.append({"id": len(clips) + 1, "start": start, "end": end,
                          "text": " ".join(word["text"] for word in words), "words": words.copy()})
            words.clear()
    for segment in segments:
        words = []
        for word in segment.words or []:
            text = word.word.strip()
            if not text:
                continue
            start, end = round(word.start * 30), round(word.end * 30)
            if words and (end - words[0]["start"] > 150 or start - words[-1]["end"] > 18):
                finish(words)
            words.append({"text": text, "start": max(0, start), "end": max(start + 1, end)})
            if text.endswith((".", "?", "!")):
                finish(words)
        finish(words)
    output.write_text(json.dumps(clips, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
