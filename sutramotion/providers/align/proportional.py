from __future__ import annotations
import re
from sutramotion.models.cuemap import CueMap, Word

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
