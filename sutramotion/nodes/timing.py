from __future__ import annotations
from sutramotion.models.cuemap import CueMap, CueSpan, SegmentTiming
from sutramotion.media.wav import frame_count

def make_cuemap(scene_id: str, segments: list[tuple[str,str,int]], head: int=9, gap: int | list[int]=8, tail: int=15) -> CueMap:
    gaps = [gap] * len(segments) if isinstance(gap, int) else gap
    if len(gaps) != len(segments) or min(head, tail, *gaps) < 0:
        raise ValueError("frame pads must be nonnegative with a gap per segment")
    cursor=head;timings=[];cues={}
    for index,(segment_id,cue,samples) in enumerate(segments):
        frames=max(1,frame_count(samples));timings.append(SegmentTiming(id=segment_id,cue=cue,start=cursor,frames=frames,samples=samples));cues[cue]=CueSpan(start=cursor,end=cursor+frames)
        cursor+=frames+(gaps[index] if index<len(segments)-1 else 0)
    return CueMap(scene_id=scene_id,total_frames=cursor+tail,cues=cues,segments=timings)
