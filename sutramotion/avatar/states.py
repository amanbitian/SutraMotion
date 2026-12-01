from __future__ import annotations
import numpy as np
from sutramotion.models.cuemap import CueMap,SAMPLES_PER_FRAME

def amplitude_visemes(samples:np.ndarray,cuemap:CueMap)->list[str]:
    x=np.asarray(samples,dtype=np.float32).reshape(-1);target=cuemap.total_frames*SAMPLES_PER_FRAME
    if len(x)<target:x=np.pad(x,(0,target-len(x)))
    frames=x[:target].reshape(cuemap.total_frames,SAMPLES_PER_FRAME);rms=np.sqrt(np.mean(frames.astype(np.float64)**2,axis=1))
    speech=np.zeros(cuemap.total_frames,dtype=bool)
    for seg in cuemap.segments:speech[seg.start:seg.start+seg.frames]=True
    voiced=rms[speech];lo,hi=(np.percentile(voiced,30),np.percentile(voiced,75)) if voiced.size else (1.,2.)
    output=[];previous="X";held=0
    for index,value in enumerate(rms):
        want="X" if not speech[index] or value<lo*.8 else "B" if value<hi else "D"
        if speech[index] and want!=previous and held<2:want=previous
        held=held+1 if want==previous else 1;output.append(want);previous=want
    return output

def apply_overrides(visemes:list[str],overrides:list[dict])->list[str]:
    result=list(visemes)
    for item in overrides:
        start,end=item["frames"];shape=item["shape"]
        if shape not in set("ABCDEFGHX") or start<0 or end>len(result) or start>=end:raise ValueError("invalid viseme override")
        result[start:end]=[shape]*(end-start)
    return result
