from __future__ import annotations
from pathlib import Path
import json
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.media.probe import probe

def check_video(path:Path,expected_width:int,expected_height:int,fps:int=30)->dict:
    info=probe(path);video=next((s for s in info["streams"] if s["codec_type"]=="video"),None);audio=next((s for s in info["streams"] if s["codec_type"]=="audio"),None)
    checks={"video_stream":video is not None,"audio_stream":audio is not None}
    if video:
        checks.update({"width":video.get("width")==expected_width,"height":video.get("height")==expected_height,"fps":video.get("r_frame_rate")==f"{fps}/1","pix_fmt":video.get("pix_fmt")=="yuv420p","codec":video.get("codec_name")=="h264"})
    if audio:checks.update({"sample_rate":audio.get("sample_rate")=="48000","audio_codec":audio.get("codec_name")=="aac"})
    run_ffmpeg(["-v","error","-i",str(path),"-f","null","-"])
    return {"passed":all(checks.values()),"checks":checks,"probe":info}
