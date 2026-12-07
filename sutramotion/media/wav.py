from __future__ import annotations
import math
import numpy as np
from sutramotion.models.cuemap import SAMPLES_PER_FRAME

def frame_count(sample_count: int) -> int:
    if sample_count < 0: raise ValueError("sample count cannot be negative")
    return math.ceil(sample_count / SAMPLES_PER_FRAME)

def assemble_scene(segments: list[tuple[str, np.ndarray]], head_frames: int, gap_frames: int | list[int], tail_frames: int) -> tuple[np.ndarray, dict]:
    gaps = [gap_frames] * len(segments) if isinstance(gap_frames, int) else gap_frames
    if len(gaps) != len(segments) or min(head_frames, tail_frames, *gaps) < 0:
        raise ValueError("frame pads must be nonnegative with a gap per segment")
    timings=[];cursor=head_frames
    for index,(segment_id,samples) in enumerate(segments):
        data=np.asarray(samples,dtype=np.float32).reshape(-1);frames=frame_count(len(data))
        timings.append({"id":segment_id,"start":cursor,"frames":frames,"samples":len(data)})
        cursor+=frames+(gaps[index] if index<len(segments)-1 else 0)
    total=cursor+tail_frames;output=np.zeros(total*SAMPLES_PER_FRAME,dtype=np.float32)
    for timing,(_,samples) in zip(timings,segments):
        data=np.asarray(samples,dtype=np.float32).reshape(-1);start=timing["start"]*SAMPLES_PER_FRAME
        output[start:start+len(data)]=data
    return output,{"total_frames":total,"segments":timings,"samples":len(output)}

def lead_seconds(samples: np.ndarray, *, silence_db: float=-45.0, margin_ms: int=40) -> float:
    """How much silence normalize() cuts from the front, to shift word times by the same amount."""
    active=np.flatnonzero(np.abs(np.asarray(samples,dtype=np.float32).reshape(-1))>=10**(silence_db/20))
    return max(0,int(active[0])-round(48_000*margin_ms/1000))/48_000 if active.size else 0.0

def normalize(samples: np.ndarray, *, silence_db: float=-45.0, margin_ms: int=40) -> tuple[np.ndarray,list[str]]:
    x=np.asarray(samples,dtype=np.float32).reshape(-1);warnings=[]
    if not x.size or not np.isfinite(x).all(): raise ValueError("audio is empty or contains non-finite samples")
    peak=float(np.max(np.abs(x)))
    if peak>1.0:warnings.append("clipping detected")
    if peak==0:return x,["silent audio detected"]
    active=np.flatnonzero(np.abs(x)>=10**(silence_db/20))
    if not active.size:return np.zeros(0,dtype=np.float32),["silent audio detected"]
    margin=round(48_000*margin_ms/1000)
    return np.clip(x[max(0,active[0]-margin):min(len(x),active[-1]+1+margin)],-1,1),warnings
