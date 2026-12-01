from __future__ import annotations
import shutil
from pathlib import Path
from sutramotion.jobs.cancellation import run_process
from sutramotion.media.ffmpeg import run_ffmpeg

def executable() -> str | None:
    local = Path(__file__).resolve().parents[3] / "data/tools/espeak/usr/bin/espeak-ng"
    return shutil.which("espeak-ng") or (str(local) if local.is_file() else None)

def synthesize(text:str,out_wav:Path,voice:str="en-us")->None:
    binary=executable()
    if binary is None:raise RuntimeError("espeak-ng is required for draft narration")
    out_wav.parent.mkdir(parents=True,exist_ok=True)
    proc=run_process([binary,"-v",voice,"-s","155","-w",str(out_wav),"--",text],timeout=60)
    if proc.returncode:raise RuntimeError(f"espeak-ng failed: {proc.stderr[-1000:]}")
    converted=out_wav.with_name(out_wav.stem+".48k.wav")
    run_ffmpeg(["-i",str(out_wav),"-ac","1","-ar","48000","-c:a","pcm_f32le",str(converted)])
    converted.replace(out_wav)
