from __future__ import annotations
import re
from sutramotion.models.cuemap import CueMap, Word

def fit_words(display: dict[str, str], cuemap: CueMap, measured: dict[str, list[tuple[float, float]]]) -> list[Word]:
    """Put measured word times (seconds from the scene start) on the written words, in whole frames.

    A segment whose measured words do not match the written ones one for one is estimated instead.
    """
    fallback = align_proportional(display, cuemap)
    words = []
    for segment in cuemap.segments:
        times = measured.get(segment.id, [])
        expected = display[segment.id].split()
        if len(times) != len(expected) or len(expected) > segment.frames:
            words.extend(word for word in fallback if word.segment_id == segment.id)
            continue
        start_limit = segment.start
        for index, (text, (begin, finish)) in enumerate(zip(expected, times)):
            last_end = segment.start + segment.frames - len(expected) + index + 1
            start = max(start_limit, min(last_end - 1, round(begin * 30)))
            end = max(start + 1, min(last_end, round(finish * 30)))
            start_limit = end
            words.append(Word(text=text, segment_id=segment.id, start=start, end=end))
    return words


def align_proportional(text_by_segment: dict[str,str], cuemap: CueMap) -> list[Word]:
    result=[]
    for segment in cuemap.segments:
        tokens=re.findall(r"\S+",text_by_segment[segment.id])
        if not tokens:continue
        if len(tokens) > segment.frames:
            # Fewer distinct frame slots than words. Keep phrases together.
            tokens = [" ".join(tokens[i * len(tokens) // segment.frames:(i + 1) * len(tokens) // segment.frames])
                      for i in range(segment.frames)]
        weights = [max(1, len(token.strip(".,!?;:"))) for token in tokens]
        available = segment.frames - len(tokens)
        total = sum(weights)
        offset = 0
        start = segment.start
        for index, (token, weight) in enumerate(zip(tokens, weights), start=1):
            offset += weight
            end = segment.start + index + round(offset / total * available)
            result.append(Word(text=token,segment_id=segment.id,start=start,end=end))
            start = end
    return result
