"""Compute nearest-rank percentiles. Missing translations stay missing."""
import json
import math
from pathlib import Path
import re
import sys

def wer(ref,hyp):
    a,b=[re.findall("[a-z]+",s.lower()) for s in [ref,hyp]]
    row=list(range(len(b)+1))
    for i,w in enumerate(a,1):
        new=[i]
        for j,v in enumerate(b,1):
            new.append(min(new[-1]+1,row[j]+1,row[j-1]+(v!=w)))
        row=new
    return row[-1]/len(a)

def pct(xs):
    return [round(sorted(xs)[math.ceil(len(xs)*p)-1],2) for p in (.5,.9)] if xs else None

def measure(path):
    data=json.loads(path.read_text(encoding="utf8"))
    rows=data["rows"]
    track=rows[0]["track"]
    manifest=json.loads(Path(__file__).with_name("samples.json").read_text())
    turns=manifest["tracks"][track]["turns"]
    speech=[r for r in rows if r.get("text") and not r.get("suppressed")]
    captions=[r for r in speech if r.get("t_caption_render")]
    def span(a,b):
        return pct([r["t_"+b]-r["t_"+a] for r in speech if r.get("t_"+b)])
    out=dict(windows=len(rows),speech=len(speech),captions=len(captions),
             asrMs=pct([r["asrMs"] for r in speech]),asr=span("speech_end","asr_recv"),
             mtFirst=span("asr_recv","mt_first_render"),mt=span("asr_recv","caption_render"),
             totalFirst=span("speech_end","mt_first_render"),total=span("speech_end","caption_render"),
             drops=sum(e["type"] in ("asr","mt") for e in data["events"]))
    if track=="overlap":
        recovery=turns[-1]["start"]+data["origin"]
        out.update(markers=sum(e["type"]=="overlap" for e in data["events"]),
                   recoveryASR=next((r["t_asr_recv"]-recovery for r in speech if r["id"]!="mixed"),None),
                   recoveryMT=next((r["t_caption_render"]-recovery for r in captions if r["id"]!="mixed"),None))
    else:
        errors=[]
        detected=0
        for turn in turns:
            hits=[r for r in speech if r["turn"]==turn["start"]]
            text=" ".join(r["text"] for r in hits)
            detected+=any(r.get("lang")=="en" and r["turn"]==turn["start"] for r in rows)
            errors.append(wer(manifest["clips"][turn["id"]]["reference"],text))
        times=[data["origin"]]+[r["t_asr_recv"] for r in speech]+[data["origin"]+turns[-1]["end"]]
        out.update(turns=len(turns),english=detected,usable=sum(w<1 for w in errors),
                   WER=round(sum(errors)/len(errors),4),maxGapASR=max(b-a for a,b in zip(times,times[1:])))
    return out

if __name__=="__main__":
    for arg in sys.argv[1:]:
        for path in Path(arg).glob("v?-*.jsonl"):
            print(path.name,measure(path))
