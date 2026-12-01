from __future__ import annotations

import re
from copy import deepcopy


def _tokens(value: str) -> list[str]:
    return re.findall(r"[^\W_]+", value.casefold())


def resolve_visual_cues(scene: dict, meta: dict) -> tuple[dict, list[str]]:
    beats = scene["params"].get("visual_beats", [])
    if not any(beat.get("phrase") for beat in beats):
        return scene, []
    scene = deepcopy(scene)
    beats = scene["params"]["visual_beats"]
    cues = {segment["cue"]: segment for segment in meta["cuemap"]["segments"]}
    warnings = []
    for beat in beats:
        phrase = _tokens(beat.get("phrase") or "")
        if not phrase:
            continue
        segment = cues[beat["cue"]]
        token_positions = [(token, word.start) for word in meta.get("words", ())
                           if word.segment_id == segment["id"] for token in _tokens(word.text)]
        tokens = [token for token, _ in token_positions]
        match = next((i for i in range(len(tokens) - len(phrase) + 1)
                      if tokens[i:i + len(phrase)] == phrase), None)
        if match is None:
            warnings.append(f"{scene['id']}: visual phrase did not align. Used the selected fallback time.")
            continue
        frame = token_positions[match][1]
        beat["at"] = min(.999999, max(0., (frame - segment["start"]) / max(1, segment["frames"] - 1)))
    beats.sort(key=lambda beat: (beat["cue"] != "establish", beat["at"]))
    return scene, warnings
