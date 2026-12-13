"""Edge transport harness (no account), plus optional live room geometry."""
import json
import os
import sys
from playwright.sync_api import sync_playwright
from replay import HOME, DATA, SCRIPT, instrument

os.environ["TEMP"]=os.environ["TMP"]=str(DATA)
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel="msedge",args=["--disable-gpu"])
    page=browser.new_page(viewport={"width":1440,"height":960})
    if "--live" in sys.argv:
        page.goto("https://www.douyu.com/6657",wait_until="domcontentloaded",timeout=60000)
        page.wait_for_selector("#js-player-controlbar [class^=right-] > i",timeout=45000)
        page.wait_for_timeout(6500)
    else:
        page.set_content('<main style="height:600px"><div id="js-player-video"></div><div id="js-player-controlbar"></div></main>')
    js=(HOME/SCRIPT).read_text(encoding="utf8")
    page.evaluate("""()=>{window.GM_getValue=(_,d)=>d;window.GM_setValue=()=>{};}""")
    page.evaluate(js[:js.rindex("})();")]+"""
      window.test={root,emit,on,cfg,start(){enabled=true},stop(){enabled=false;detach()}};
      })();""")
    if "--live" in sys.argv:
        page.evaluate("test.emit('caption',{text:'Hello, this is a test',visible:'字幕安全区测试',done:true})")
        for mode in ("normal","web","system"):
            def reveal():
                page.mouse.move(490,230)
                page.mouse.move(550,290,steps=6)
                page.wait_for_timeout(650)
            reveal()
            if mode!="normal":
                page.locator("#js-player-controlbar [class^=right-] > i:visible").nth(-2 if mode=="web" else -1).click(timeout=5000)
                page.wait_for_timeout(1100)
                reveal()
            page.evaluate("test.emit('caption',{text:'Hello, this is a test',visible:'字幕安全区测试',done:true})")
            page.wait_for_timeout(150)
            d=page.evaluate("""()=>{
              const bar=document.querySelector('#js-player-controlbar > [class^=ControlBar-]');
              const right=bar.querySelector('[class^=right-]');
              const controls=[...bar.querySelectorAll('[class^=left-] > i')].slice(0,2).concat(
                ['volume-','rate-','showdanmuWrap-'].map(k=>right.querySelector(`[class^="${k}"]`)),
                [...right.querySelectorAll(':scope > i')].filter(e=>e.offsetWidth).slice(-2));
              const box=test.root.getElementById('group').getBoundingClientRect();
              return {full:!!document.fullscreenElement,width:bar.offsetWidth,gap:bar.getBoundingClientRect().top-box.bottom,
                hits:controls.map(e=>{if(!e)return false;const b=e.getBoundingClientRect();
                  const hit=document.elementFromPoint(b.x+b.width/2,b.y+b.height/2);
                  return e.contains(hit) || [e.className,b.width,b.height,hit?.className]})};
            }""")
            print(json.dumps(dict(mode=mode,**d)),flush=True)
            assert d["hits"]==[True]*7 and d["gap"]>=0 and d["full"]==(mode=="system")
    else:
        for v in ("v2","v3"):
            p=browser.new_page()
            p.set_content('<div></div>')
            p.evaluate("window.GM_getValue=(_,d)=>d")
            p.evaluate(instrument(v)+"window.play=replay;})();")
            assert not p.evaluate("play({pcm:'AAAAAA==',turns:[]}).then(r=>r.rows.length)")
        result=page.evaluate("""async()=>{
          const {root,emit,on,cfg,start,stop}=test;
          const get=id=>root.getElementById(id).textContent;
          const sent=[], captions=[], done=[], drops=[], requests=[];
          window.GM_getValue=()=>true;
          window.GM_xmlhttpRequest=o=>{
            if(!JSON.parse(o.data).stream)throw Error('not streaming');
            sent.push(Date.now());
            let feed;
            const stream=new ReadableStream({start(c){feed=c}});
            requests.push({feed,o});
            const status=sent.length===6?429:200;
            queueMicrotask(()=>o.onloadstart({response:stream,status}));
            return {abort(){o.onabort()}};
          };
          const tick=()=>new Promise(r=>setTimeout(r,10));
          function write(i,text,finish=false){
            const bytes=new TextEncoder().encode('data: '+JSON.stringify({choices:[{delta:{content:text}}]})+'\\r\\n\\r\\n'+(finish?'data: [DONE]\\n\\n':''));
            const cut=bytes.findIndex(n=>n>=128)+1;
            const c=requests[i].feed;
            c.enqueue(bytes.slice(0,cut));c.enqueue(bytes.slice(cut));
            if(finish)c.close();
          }
          function say(text){
            const at=Date.now();
            emit('speech',{lang:'en',text,at,t_asr_recv:at,t_speech_end:at-320,asrMs:160});
          }
          on('timed',j=>done.push(j.text));
          on('drop',j=>drops.push(j));
          start();say('A');
          const original=get('original');
          await tick();say('B');say('C');say('D');say('E');
          const limit=sent.length;
          await tick();write(1,'乙',true);await tick();
          const buffered=get('translation');
          write(0,'甲');await tick();
          const first=get('translation');
          write(0,'一',true);await tick();
          write(2,'丁',true);write(3,'戊',true);await tick();
          const timing=get('timing');
          stop();start();cfg.dual=false;say('F');await tick();
          const blank=get('original');write(4,'己',true);await tick();
          const only=get('translation');
          say('limit');await tick();say('skip');await tick();
          const blocked=sent.length;
          await new Promise(r=>setTimeout(r,5050));
          say('G');await tick();write(6,'庚',true);await tick();
          stop();
          return {original,limit,buffered,first,done,drops,blank,only,timing,blocked,retryMs:sent[6]-sent[5]};
        }""")
        print(json.dumps(result,ensure_ascii=True))
        assert result["original"]=="A" and result["limit"]==2 and not result["buffered"]
        assert result["first"]=="甲" and result["done"]==list("ABDEFG") and len(result["drops"])==3
        assert result["blocked"]==6 and 5000<=result["retryMs"]<=15000
        assert not result["blank"] and result["only"]=="己" and "总计" in result["timing"]
    browser.close()
