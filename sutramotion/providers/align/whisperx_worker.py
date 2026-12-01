from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def main() -> None:
    import nltk
    import torch
    import whisperx

    nltk.data.find("tokenizers/punkt_tab/english/")
    model_path, sound, request, output = sys.argv[1:]
    device = "cuda:0" if os.environ.get("SUTRAMOTION_DEVICE") == "gpu" else "cpu"
    torch.set_num_threads(2)
    model, metadata = whisperx.load_align_model(
        "en", device, model_name=model_path, model_cache_only=True,
    )
    spans = json.loads(Path(request).read_text(encoding="utf-8"))
    samples = whisperx.load_audio(sound)
    result = []
    for span in spans:
        segment_id = span.pop("id")
        aligned = whisperx.align([span], model, metadata, samples, device, return_char_alignments=False)
        result.append({"segment_id": segment_id, "words": aligned["word_segments"]})
    Path(output).write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
