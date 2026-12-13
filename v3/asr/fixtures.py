"""Build 16 kHz replay inputs from the GMU Speech Accent Archive. No redistribution."""
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import av
import numpy as np

HOME = Path(__file__).resolve().parents[1]
DATA = Path(r"F:\Workbench\opencode\_scratch\douyu-live-subtitle")
PIN = HOME / "samples.json"
URL = "https://www.kaggle.com/api/v1/datasets/download/rtatman/speech-accent-archive/recordings%2Frecordings%2F"
cuts = {
    "japanese1": (620,2196), "japanese3": (812,2292), "japanese4": (556,1748),
    "korean1": (1708,2868), "korean4": (620,2068),
    "mandarin1": (1196,2548), "mandarin2": (844,2260), "mandarin3": (844,2260),
    "mandarin4": (684,2100), "mandarin5": (396,1556),
    "polish1": (588,1428), "polish3": (460,1588), "polish4": (780,2292), "polish5": (332,1524),
    "russian1": (300,1588), "russian2": (780,2068), "russian3": (556,1780)
}

def digest(data):
    return hashlib.sha256(data).hexdigest()

def decode(name):
    path = DATA / (name+".mp3")
    if not path.exists():
        subprocess.run(["curl.exe","-fsSL","--retry","3",URL+path.name,"-o",str(path)],check=True)
    r = av.AudioResampler(format="fltp",layout="mono",rate=16000)
    with av.open(str(path)) as container:
        audio = np.concatenate([o.to_ndarray()[0] for f in container.decode(audio=0)
                                for o in r.resample(f)])
    return audio, digest(path.read_bytes())

def pcm(audio):
    return np.rint(np.clip(audio,-1,1)*32767).astype("<i2").tobytes()

def build():
    DATA.mkdir(parents=True,exist_ok=True)
    pins = {"url":URL, "clips":{}, "tracks":{}}
    clips = {}
    recordings = {}
    for name,(start,end) in cuts.items():
        audio,sha = decode(name)
        recordings[name]=audio
        clip=audio[start*16:end*16]
        clips[name]=clip
        pins["clips"][name]=dict(source=sha,start=start,end=end,sha256=digest(pcm(clip)),
                                 reference="Please call Stella")
    tracks={}
    def save(name,audio,turns):
        data=pcm(audio)
        pins["tracks"][name]=dict(ms=len(data)/32,sha256=digest(data),turns=turns)
        tracks[name]=dict(name=name, turns=turns, pcm=base64.b64encode(data).decode())

    for name,gap,rounds in [("accent",1750,1),("rapid",180,3)]:
        parts=[]
        turns=[]
        cursor=0
        for key in list(clips)*rounds:
            a=clips[key]
            turns.append(dict(id=key,start=cursor,end=cursor+len(a)//16))
            cursor=turns[-1]["end"]+gap
            parts.extend([a,np.zeros(gap*16)])
        save(name,np.concatenate(parts),turns)

    # Two continuous readers, the second active for 1.8 s out of each 3 s.
    def reader(key):
        a=recordings[key][cuts[key][0]*16:]
        return np.resize(a,16000*36) * (.07/np.std(a))
    a,b=reader("japanese1"),reader("mandarin3")
    mixed=a + b*((np.arange(len(b))%48000)<28800)
    save("overlap",np.concatenate([mixed,np.zeros(2880),clips["russian1"],np.zeros(32000)]),
         [dict(id="mixed",start=0,end=36000),dict(id="russian1",start=36180,end=37468)])
    if PIN.exists():
        if pins!=json.loads(PIN.read_text()):
            raise ValueError("sample hash or timing mismatch")
    elif "--pin" in sys.argv:
        PIN.write_text(json.dumps(pins,indent=2)+"\n")
    else:
        raise ValueError("missing sample manifest")
    for name,track in tracks.items():
        (DATA/(name+".json")).write_text(json.dumps(track))
    print(DATA, {k:v["ms"] for k,v in pins["tracks"].items()})

if __name__=="__main__":
    build()
