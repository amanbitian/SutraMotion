from __future__ import annotations

from math import ceil
from pathlib import Path

import numpy as np
import soundfile as sf

from sutramotion.models.cuemap import SAMPLE_RATE, SAMPLES_PER_FRAME, CueMap


def _chord(notes: tuple[int, ...], duration: float) -> np.ndarray:
    t = np.arange(round(SAMPLE_RATE * duration), dtype=np.float32) / SAMPLE_RATE
    envelope = np.clip(np.minimum(t / .15, (duration - t) / .25), 0, 1)
    return sum(np.sin(2 * np.pi * (440 * 2 ** ((note - 69) / 12)) * t)
               for note in notes) * envelope / len(notes)


def marked_cue_samples(cuemap: CueMap, beats: list[dict], offset: int = 0) -> list[int]:
    """Map marked beats to the first frame where their callout becomes active."""
    segments = {segment.cue: segment for segment in cuemap.segments}
    frames = set()
    for beat in beats:
        if not beat.get("sound"):
            continue
        timing = segments[beat["cue"]]
        distance = ceil(beat["at"] * max(1, timing.frames - 1))
        if distance < timing.frames:
            frames.add(offset + timing.start + distance)
    return [frame * SAMPLES_PER_FRAME for frame in sorted(frames)]


def _soft_tap() -> np.ndarray:
    # Filtered noise gives a short percussive accent without a sustained pitch.
    length = round(SAMPLE_RATE * .065)
    window = np.hanning(33)
    noise = np.random.default_rng(0).standard_normal(length)
    t = np.arange(length) / SAMPLE_RATE
    envelope = np.minimum(t * 500, 1) * np.exp(-72 * t) * np.minimum((.065 - t) * 500, 1)
    tap = np.convolve(noise, window / window.sum(), mode="same") * envelope
    return (tap / np.max(np.abs(tap))).astype(np.float32)


def mix_film_audio(narration: np.ndarray, mode: str, cue_samples: list[int],
                   music: Path | None = None, *, silent: bool = False, duck_music: bool = False) -> np.ndarray:
    mix = narration.copy()
    if music or mode in {"score", "score_and_cues"}:
        if music:
            score, rate = sf.read(music, dtype="float32")
            if rate != SAMPLE_RATE or score.ndim != 1 or not len(score):
                raise ValueError("Expected mono 48 kHz explainer music")
            score = np.nan_to_num(score, nan=0, posinf=0, neginf=0)
            score = score / max(0.15, float(np.max(np.abs(score))))
        else:
            score = np.concatenate([_chord(notes, 1.75) for notes in
                                    ((48, 55, 64), (45, 52, 60), (41, 48, 57), (43, 50, 62))])
        repeats = ceil(len(mix) / len(score))
        if repeats > 1:
            edge = min(SAMPLE_RATE // 20, len(score) // 2)
            if edge:
                score[:edge] *= np.linspace(0, 1, edge)
                score[-edge:] *= np.linspace(1, 0, edge)
        score = np.tile(score, repeats)[:len(mix)]
        edge = min(SAMPLE_RATE // 3, len(mix) // 2)
        if edge:
            score[:edge] *= np.linspace(0, 1, edge)
            score[-edge:] *= np.linspace(1, 0, edge)
        if duck_music and not silent:
            block_size = SAMPLE_RATE // 25
            gain = .09
            for start in range(0, len(mix), block_size):
                end = min(start + block_size, len(mix))
                segment = narration[start:end]
                rms = float(np.sqrt(np.mean(segment * segment)))
                target = .034 if rms > .014 else .09
                # A quick attack and slower release keep the score steady between words.
                next_gain = gain + (target - gain) * (.58 if target < gain else .075)
                mix[start:end] += score[start:end] * np.linspace(gain, next_gain, end - start, dtype=np.float32)
                gain = next_gain
        else:
            mix += score * (0.24 if silent else 0.045)
    if cue_samples and mode in {"cues", "score_and_cues"}:
        tap = _soft_tap()
        for start in cue_samples:
            stop = min(len(mix), start + len(tap))
            mix[start:stop] += tap[:stop - start] * (.065 if silent else .032)
    return mix
