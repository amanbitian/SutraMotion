from __future__ import annotations
from dataclasses import dataclass
from textwrap import wrap

FPS=30
@dataclass(frozen=True)
class Caption:
    start:int
    end:int
    text:str

def stamp(frame:int,separator:str=",")->str:
    ms=round(frame/FPS*1000);h,ms=divmod(ms,3_600_000);m,ms=divmod(ms,60_000);s,ms=divmod(ms,1000)
    return f"{h:02}:{m:02}:{s:02}{separator}{ms:03}"

def make_captions(text_by_segment:dict[str,str],segments:list[dict],*,max_chars:int=42,max_lines:int=2,minimum_frames:int=30)->list[Caption]:
    captions = []
    for seg in segments:
        lines = wrap(" ".join(text_by_segment[seg["id"]].split()), width=max_chars)
        blocks = ["\n".join(lines[index:index + max_lines]) for index in range(0, len(lines), max_lines)]
        if not blocks:
            continue
        if seg["frames"] < len(blocks):
            raise ValueError(f"too many captions for segment {seg['id']}")
        # Keep captions within the actual speech window, even when that makes
        # an unusually short block fall under the preferred minimum duration.
        widths = [len(block) for block in blocks]
        remaining = seg["frames"] - (minimum_frames * len(blocks))
        floor = minimum_frames if remaining >= 0 else 1
        remaining = seg["frames"] - floor * len(blocks)
        cursor = seg["start"]
        cumulative = 0
        total = sum(widths)
        for index, (block, width) in enumerate(zip(blocks, widths), start=1):
            cumulative += width
            end = seg["start"] + floor * index + round(remaining * cumulative / total)
            captions.append(Caption(cursor, end, block))
            cursor = end
    return captions

def render_srt(captions:list[Caption])->str:
    return "\n\n".join(f"{i}\n{stamp(c.start)} --> {stamp(c.end)}\n{c.text}" for i,c in enumerate(captions,1))+"\n"

def render_vtt(captions:list[Caption])->str:
    return "WEBVTT\n\n"+"\n\n".join(f"{stamp(c.start,'.')} --> {stamp(c.end,'.')}\n{c.text}" for c in captions)+"\n"

def group_words(words:list[dict],max_words:int=4)->list[list[dict]]:
    groups=[];current=[];segment=None
    for word in words:
        if current and (word["segment_id"]!=segment or len(current)>=max_words or current[-1]["text"].endswith((".","!","?",","))):groups.append(current);current=[]
        current.append(word);segment=word["segment_id"]
    if current:groups.append(current)
    return groups


def captions_from_words(words, *, max_chars: int = 42, max_lines: int = 2) -> list[Caption]:
    """Wrap captions at whole words and use the aligned start and end frames."""
    result = []
    group = []
    for word in words:
        candidate = group + [word]
        lines = wrap(" ".join(item.text for item in candidate), width=max_chars)
        if group and (word.segment_id != group[-1].segment_id or len(lines) > max_lines
                      or word.end - group[0].start > FPS * 6):
            result.append(Caption(group[0].start, group[-1].end, "\n".join(
                wrap(" ".join(item.text for item in group), width=max_chars))))
            group = []
        group.append(word)
    if group:
        result.append(Caption(group[0].start, group[-1].end, "\n".join(
            wrap(" ".join(item.text for item in group), width=max_chars))))
    return result
