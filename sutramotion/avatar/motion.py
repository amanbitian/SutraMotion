from __future__ import annotations
import math
import random

def motion_timeline(scene_id:str,total_frames:int)->list[dict]:
    rng=random.Random(scene_id);blinks={};cursor=rng.randint(75,165)
    while cursor<total_frames:
        for offset,shape in enumerate(("half","closed","closed","half")):blinks[cursor+offset]=shape
        cursor+=rng.randint(75,165)
    return [{"eyes":blinks.get(f,"open"),"breath":1+.006*math.sin(2*math.pi*f/(30*4)),"sway":.5*math.sin(2*math.pi*f/(30*6))} for f in range(total_frames)]
