from __future__ import annotations
from pathlib import Path
import soundfile as sf
import numpy as np

def load_recording(path:Path)->np.ndarray:
    if not path.is_file():raise FileNotFoundError(f"recorded narration not found: {path}")
    audio,rate=sf.read(path,dtype="float32",always_2d=True)
    if rate!=48000:raise ValueError(f"recorded narration must be normalized to 48000 Hz, got {rate}")
    if audio.shape[1]>1:audio=audio.mean(axis=1,keepdims=True)
    return audio.reshape(-1)
