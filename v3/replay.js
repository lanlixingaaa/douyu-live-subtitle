// Injected only by replay.py. Playback is independent of player capture.
async function replay(track) {
  if (enabled) throw Error('请先停止译听');
  const rows=[], samples=new Int16Array(Uint8Array.from(atob(track.pcm),c=>c.charCodeAt(0)).buffer);
  const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  let Chunk, offset=0;
  class Processor {
    port={postMessage:msg=>{
      if (!msg.data) return;
      const end=offset/16, start=end-msg.data.byteLength/32;
      const matches=track.turns.filter(t=>Math.min(t.end,end)-Math.max(t.start,start)>150);
      const turn=matches.at(-1);
      const row={track:track.name,start,end,id:turn?.id,turn:turn?.start,
        t_speech_start:origin+Math.max(start,turn?.start??start),
        t_speech_end:origin+Math.min(end,turn?.end??end-msg.tailMs)};
      rows.push(row);
      consume({...msg,trace:row},epoch);
    }};
  }
  const AudioWorkletProcessor=Processor, registerProcessor=(_,c)=>Chunk=c;
  // CHUNKER
  audioModule();
  const chunk=new Chunk();
  const origin=Date.now();
  enabled=modelReady=true;
  video={volume:1};
  try {
    for (let i=0;i<samples.length+32000;i+=320) {
      offset=i+320;
      await pause(Math.max(0,origin+offset/16-Date.now()));
      const frame=new Float32Array(320);
      for(let k=0;k<320;k++) frame[k]=(samples[i+k]||0)/32767;
      chunk.process([[frame]]);
    }
    const deadline=Date.now()+8500;
    while (pending() && Date.now()<deadline) await pause(40);
    return {origin,rows,events:events.splice(0)};
  } finally {
    video=null;
    enabled=modelReady=false;
    detach();
  }
}
const events=[];
on('weak',j=>{j.trace.suppressed=true;});
on('drop',type=>events.push({type,at:Date.now()}));
on('overlap',()=>events.push({type:'overlap',at:Date.now()}));
on('timed',j=>{
  Object.assign(j.trace,Object.fromEntries(Object.entries(j).filter(([k])=>k.startsWith('t_'))),
    {zh:j.zh});
});
