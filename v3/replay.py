"""Generate an instrumented Tampermonkey build or run Edge without cloud access."""
import argparse
import base64
import json
import os
from pathlib import Path
import time
from urllib.request import Request, urlopen

HOME=Path(__file__).resolve().parent
DATA=Path(r"F:\Workbench\opencode\_scratch\douyu-live-subtitle")
V2=Path(r"F:\Workbench\artifacts\douyu-live-subtitle\v2")
SCRIPT="douyu-live-subtitle.user.js"

def instrument(v):
    source=((HOME if v=="v3" else V2)/SCRIPT).read_text(encoding="utf8")
    hook=(HOME/"replay.js").read_text(encoding="utf8")
    hook=hook.replace("// CHUNKER",source[source.index("function audioModule"):source.index("  let ctx,")])
    def edit(old,new):
        nonlocal source
        assert source.count(old)==1,old
        source=source.replace(old,new)
    edit("consume({data,tailMs","consume({trace,data,tailMs")
    edit("latest = {data,", "latest = {trace,data,")
    edit("const r = await request(cfg.local+'/transcribe'", "job.trace.t_asr_send=Date.now(); const r = await request(cfg.local+'/transcribe'")
    edit("        });\n        if (run !== epoch) return;", """        });
        Object.assign(job.trace,{t_asr_recv:Date.now(),asrMs:r.ms,state:r.state,lang:r.lang,text:r.text,
          score:r.score,noSpeech:r.noSpeech,crowded:r.crowded,confidence:r.confidence});
        if (run !== epoch) return;""")
    edit("setInterval(bind,1000);","")
    if v=="v2":
        edit("emit('speech', {text:", "emit('speech', {trace:job.trace,text:")
        edit("const zh=await translate(job.text,prev);","job.trace.t_mt_send=Date.now();const zh=await translate(job.text,prev);job.trace.t_mt_recv=Date.now();")
        edit("emit('caption',{...job,zh});","""emit('caption',{...job,zh});
          Object.assign(job.trace,{zh,t_mt_first_token:job.trace.t_mt_recv,t_mt_first_render:Date.now(),t_caption_render:Date.now()});""")
        hook+="\nconst pending=()=>recognizing||translating||queue.length;\n"
    else:
        edit("delete job.data;", "delete job.data;Object.assign(job,job.trace);")
        edit("emit('overlap',job);","job.trace.suppressed=true;emit('overlap',job);")
        hook+="\nconst pending=()=>recognizing||queue.length;\n"
    edit("$('power').onclick=()=>toggle(!enabled);", """$('power').onclick=()=>{};""")
    return source[:source.rindex("})();")]+hook

def export(v):
    js=instrument(v).replace("// @name         斗鱼 · 译听", "// @name         译听回放 "+v)+"""
    $('power').textContent='1× 回放 VERSION';
    $('power').onclick=()=>{
      const f=document.createElement('input');
      f.type='file'; f.accept='.json';
      f.onchange=async()=>{
        $('power').disabled=true;
        try {
          const track=JSON.parse(await f.files[0].text());
          if (!GM_getValue('credential','')) throw Error('请在设置内配置翻译');
          await sessionStart();startHeartbeat();
          for (let i=0;i<120;i++) {
            if ((await request(cfg.local+'/health')).ready) break;
            await new Promise(r=>setTimeout(r,250));
          }
          if (!(await request(cfg.local+'/health')).ready) throw Error('ASR 未就绪');
          const result=await replay(track);
          const a=document.createElement('a');
          a.href=URL.createObjectURL(new Blob([JSON.stringify(result)+'\\n']));
          a.download='VERSION-'+track.name+'.jsonl';a.click();
          setTimeout(()=>URL.revokeObjectURL(a.href),30000);
        } catch(e) {status(e.message);}
        finally {stopHeartbeat();sessionStop().catch(()=>{});$('power').disabled=false;}
      };
      f.click();
    };
    })();""".replace("VERSION",v)
    (DATA/(v+"-replay.user.js")).write_text(js,encoding="utf8")

def run(v,port,tracks):
    from playwright.sync_api import sync_playwright
    base=f"http://127.0.0.1:{port}"
    def call(path,body=None):
        h={"X-Douyu-Subtitle":"1","Content-Type":"application/octet-stream" if path=="/transcribe" else "application/json"}
        for _ in range(5):
            try:
                return json.load(urlopen(Request(base+path,body,h),timeout=10))
            except Exception as e:
                if getattr(e,"code",0)!=429: raise
                time.sleep(.08)
        raise RuntimeError("ASR busy")
    def post(data):
        return call("/transcribe",base64.b64decode(data))
    client=b'{"clientId":"edge-offline"}'
    assert ("turbo" in call("/health")["model"])==(v=="v3")
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="msedge",args=["--disable-gpu"])
        p=browser.new_page()
        p.set_content('<div><div id="js-player-video"></div><div id="js-player-controlbar"></div></div>')
        p.expose_function("post",post)
        p.evaluate("""()=>{
          window.GM_getValue=(_,d)=>d;window.GM_setValue=()=>{};
          window.GM_xmlhttpRequest=o=>{
            if(!o.url.endsWith('/transcribe')) return {abort(){}};
            post(btoa(String.fromCharCode(...new Uint8Array(o.data)))).then(
              r=>o.onload({status:200,responseText:JSON.stringify(r)}),o.onerror);
            return {abort(){}};
          };
        }""")
        p.evaluate(instrument(v)+"\nwindow.play=replay;})();")
        call("/session/start",client)
        try:
            deadline=time.monotonic()+90
            while not call("/health")["ready"]:
                call("/session/heartbeat",client)
                if time.monotonic()>deadline: raise RuntimeError("ASR unavailable")
                time.sleep(.2)
            for name in tracks:
                track=json.loads((DATA/(name+".json")).read_text())
                p.evaluate("t=>{window.result=null;play(t).then(x=>window.result=x)}",track)
                until=time.monotonic()+len(track["pcm"])/42000+20
                while not (result:=p.evaluate("window.result")):
                    call("/session/heartbeat",client)
                    if time.monotonic()>until: raise RuntimeError("playback stalled")
                    p.wait_for_timeout(1000)
                with (DATA/(v+"-"+name+".jsonl")).open("w",encoding="utf8") as f:
                    print(json.dumps(result,ensure_ascii=False),file=f)
                print(name,len(result["rows"]),result["events"],flush=True)
        finally:
            call("/session/stop",client)
            browser.close()

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("version",choices=["v2","v3"])
    parser.add_argument("--port",type=int)
    parser.add_argument("--tracks",nargs="+",default=["accent","rapid","overlap"])
    args=parser.parse_args()
    DATA.mkdir(parents=True,exist_ok=True)
    os.environ["TEMP"]=os.environ["TMP"]=str(DATA)
    if args.port: run(args.version,args.port,args.tracks)
    else: export(args.version)
