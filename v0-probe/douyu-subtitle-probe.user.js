// ==UserScript==
// @name         Douyu Stage 0 probe
// @namespace    workbench.douyu.probe
// @version      0.2
// @match        https://www.douyu.com/*
// @noframes
// @run-at       document-start
// @grant        GM_xmlhttpRequest
// @grant        unsafeWindow
// @connect      api.deepseek.com
// @connect      127.0.0.1
// ==/UserScript==
(() => {
  'use strict';
  if (!/^\/\d+\/?$/.test(location.pathname)) return;
  const w = unsafeWindow;
  const log = (test, data) => console.log('DY0 ' + JSON.stringify({
    at: new Date().toISOString(), room: location.pathname, test, ...data
  }));
  const video = () => [...document.querySelectorAll('video')].find(v => v.offsetWidth && v.readyState >= 2);
  const mse = {calls: 0, bytes: 0, audioCalls: 0};
  const types = new WeakMap();
  const mp = w.MediaSource.prototype, sp = w.SourceBuffer.prototype;
  const add = mp.addSourceBuffer, append = sp.appendBuffer;
  mp.addSourceBuffer = function(type) {
    const buffer = add.call(this, type);
    types.set(buffer, /^audio\//i.test(type));
    return buffer;
  };
  sp.appendBuffer = function(data) {
    const result = append.call(this, data);
    mse.calls++;
    mse.bytes += data.byteLength;
    if (types.get(this)) mse.audioCalls++;
    return result;
  };
  document.addEventListener('securitypolicyviolation', e => {
    if (['blob','wasm-eval','eval'].includes(e.blockedURI) || e.blockedURI.startsWith('ws://127.0.0.1'))
      log('CSP', {directive: e.effectiveDirective, disposition: e.disposition});
  });
  log('start', {state: document.readyState, manager: GM_info.scriptHandler, version: GM_info.version});

  async function check(test, fn) {
    const start = performance.now();
    try {
      const data = await fn();
      log(test, {ms: Math.round(performance.now()-start), ...data});
    } catch (e) { log(test, {error: e.name || 'Error'}); }
  }
  function http(local) {
    return new Promise(resolve => GM_xmlhttpRequest({
      method: local ? 'POST' : 'GET', anonymous: true, timeout: 12000,
      url: local ? 'http://127.0.0.1:18765/probe' : 'https://api.deepseek.com/models',
      data: local ? 'ping' : undefined,
      onload: r => resolve({status:r.status, pong:local ? r.responseText === 'pong' : undefined}),
      ontimeout: () => resolve({error:'Timeout'}), onerror: () => resolve({error:'Network'})
    }));
  }
  function ping(channel, socket) {
    return new Promise(resolve => {
      const done = data => {
        clearTimeout(timer);
        socket ? channel.close() : channel.terminate();
        resolve(data);
      };
      const timer = setTimeout(() => done({error:'Timeout'}), 10000);
      channel.onerror = () => done({error:'Channel'});
      channel.onmessage = e => done({pong:e.data === 'pong'});
      if (socket) channel.onopen = () => channel.send('ping');
      else channel.postMessage('ping');
    });
  }
  async function runtime() {
    await check('B1.https', () => http(false));
    await check('B2.http', () => http(true));
    await check('B2.ws', () => ping(new w.WebSocket('ws://127.0.0.1:18765/probe'), true));
    await check('B3.wasm', async () => {
      await w.WebAssembly.instantiate(new Uint8Array([0,97,115,109,1,0,0,0]));
      return {instantiated:true};
    });
    await check('B3.gpu', async () => ({adapter:!!(await w.navigator.gpu?.requestAdapter())}));
    await check('B3.worker', async () => {
      const url = w.URL.createObjectURL(new w.Blob(["onmessage=()=>postMessage('pong')"], {type:'text/javascript'}));
      try { return await ping(new w.Worker(url), false); }
      finally { w.URL.revokeObjectURL(url); }
    });
    await check('B3.cache', async () => {
      const key = 'dy0-' + crypto.randomUUID();
      const cache = await w.caches.open(key);
      const bytes = 100*1024*1024;
      try {
        const data = new Uint8Array(bytes);
        for (let i=0;i<bytes;i+=65536) crypto.getRandomValues(data.subarray(i,i+65536));
        await cache.put('/'+key, new w.Response(data));
        const copy = new Uint8Array(await (await cache.match('/'+key)).arrayBuffer());
        return {bytes:copy.length, equal:copy.length===bytes && copy.every((v,i)=>v===data[i])};
      } finally { await w.caches.delete(key); }
    });
  }

  // Run on the render clock. Main-thread callback timing is not PCM continuity.
  function installMeter() {
  class Meter extends AudioWorkletProcessor {
    frames=0; gaps=0; maxGap=0; zeros=0; range=[Infinity,0]; energy=[]; blocks=0;
    process([input]) {
      if (!input.length) return true;
      const count=input[0].length;
      if (this.frames && currentFrame!==this.next) {
        this.gaps++;
        this.maxGap=Math.max(this.maxGap,currentFrame-this.next);
      }
      this.next=currentFrame+count;
      let sum=0;
      for(let c=0;c<input.length;c++) {
        let e=0;
        for(const x of input[c]) e+=x*x;
        this.energy[c]=(this.energy[c]||0)+e;
        sum+=e;
      }
      const rms=Math.sqrt(sum/(count*input.length));
      this.range[0]=Math.min(this.range[0],rms);
      this.range[1]=Math.max(this.range[1],rms);
      if (!sum) this.zeros++;
      this.blocks++;
      this.frames+=count;
      if (this.frames<31*sampleRate) return true;
      const {frames,blocks,gaps,maxGap,zeros,range}=this;
      this.port.postMessage({frames,blocks,gaps,maxGap,zeros,range,seconds:frames/sampleRate,
        channels:this.energy.length,rms:this.energy.map(x=>Math.sqrt(x/frames))});
      return false;
    }
  }
  registerProcessor('meter', Meter);
  }
  const graphs = new WeakMap();
  async function audio(method) {
    const v = video();
    if (!v) throw new Error('video');
    if (method === 'MSE') return {...mse, source:v.srcObject?.constructor.name, hooked:sp.appendBuffer !== append};
    let stream, source, processor, mute;
    const direct = method === 'element';
    const ctx = (direct && graphs.get(v)?.ctx) || new AudioContext();
    try {
      const resume = ctx.resume();
      if (direct) {
        source = graphs.get(v)?.source || ctx.createMediaElementSource(v);
        if (!graphs.has(v)) source.connect(ctx.destination);
        graphs.set(v,{ctx,source});
      } else {
        stream = method === 'tab' ? await navigator.mediaDevices.getDisplayMedia({
          video:true, audio:{suppressLocalAudioPlayback:false}, preferCurrentTab:true
        }) : v.captureStream();
        if (!stream.getAudioTracks().length) return {error:'NoAudioTrack'};
        source = ctx.createMediaStreamSource(stream);
      }
      await resume;
      const url=URL.createObjectURL(new Blob(['(',installMeter.toString(),')()'],{type:'text/javascript'}));
      try { if (!ctx.meterReady) await ctx.audioWorklet.addModule(url); ctx.meterReady=true; }
      finally { URL.revokeObjectURL(url); }
      processor = new AudioWorkletNode(ctx,'meter');
      mute = ctx.createGain();
      mute.gain.value = 0;
      source.connect(processor).connect(mute).connect(ctx.destination);
      const quality = () => {
        const q = v.getVideoPlaybackQuality();
        return [v.currentTime,q.totalVideoFrames,q.droppedVideoFrames,v.webkitAudioDecodedByteCount];
      };
      const before = quality(), start = performance.now();
      log('A.'+method+'.begin', {hz:ctx.sampleRate, muted:v.muted, volume:v.volume,
        trackChannels:stream?.getAudioTracks()[0].getSettings().channelCount,
        surface:stream?.getVideoTracks()[0]?.getSettings().displaySurface});
      const stats=await new Promise((resolve,reject) => {
        const timer = setTimeout(() => reject(new DOMException('','TimeoutError')),45000);
        processor.port.onmessage = e => {clearTimeout(timer);resolve(e.data);};
      });
      return {...stats,
        delta:quality().map((x,i)=>x-before[i]), sameVideo:v===video(), elapsed:performance.now()-start};
    } finally {
      if (processor) { processor.port.close(); source.disconnect(processor); processor.disconnect(); mute.disconnect(); }
      stream?.getTracks().forEach(t=>t.stop());
      if (!direct || !graphs.has(v)) await ctx.close();
    }
  }
  function layout(mode) {
    const bar=document.querySelector('#js-player-controlbar > [class^="ControlBar-"]');
    let host=bar.parentElement;
    while (!host.contains(video())) host=host.parentElement;
    const rect=e=>{const {x,y,width,height}=e.getBoundingClientRect();return [x,y,width,height];};
    const name=e=>e && (e.id?'#'+e.id:e.tagName+'.'+[...e.classList].join('.'));
    const left=bar.querySelector('[class^="left-"]'), right=bar.querySelector('[class^="right-"]');
    const icons=[...right.querySelectorAll(':scope > i')].filter(e=>e.offsetWidth);
    const controls=[...left.querySelectorAll(':scope > i')].slice(0,2).concat(
      ['volume-','rate-','showdanmuWrap-'].map(s=>right.querySelector(`[class^="${s}"]`)),icons.slice(-2));
    return {mode,host:name(host),unique:document.querySelectorAll(name(host)).length,
      fullscreen:name(document.fullscreenElement), viewport:[innerWidth,innerHeight],dpr:devicePixelRatio,
      player:rect(host),bar:rect(bar),hidden:bar.classList.contains('is-hidden'),
      controls:controls.map(rect),safe:Math.ceil(host.getBoundingClientRect().bottom-bar.getBoundingClientRect().top+16)};
  }
  let busy=false;
  document.addEventListener('keydown',async e=>{
    if (!e.isTrusted || !e.altKey || !e.shiftKey || e.repeat) return;
    const key=e.code.slice(-1);
    if ('789'.includes(key)) return check('C',()=>layout(key));
    if (busy || !'12345'.includes(key)) return;
    busy=true;
    const method=['','capture','element','MSE','tab'][key];
    try { await (method ? check('A.'+method,()=>audio(method)) : runtime()); }
    finally { busy=false; }
  },true);
})();
