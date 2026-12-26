// The device's own recorded video on this screen: no second encoding, the picture is decoded by the phone's or box's hardware.
// vision_rtc.js treats the player like a WebRTC peer, so waiting, recovery and the drawing over the picture stay the same.
import {initSegment,mediaSegment,parameterSets,readMessage} from './hevc_mp4.js';

export const PROBE='video/mp4; codecs="hvc1.1.6.L120.B0"';
const LAG=.12,FAST=.32,JUMP=.9,KEEP=4,MAX_QUEUE=40,PAUSE=120000; // s, s, s, s, frames, ms without another try after a failure
const constructorOf=target=>target.ManagedMediaSource||target.MediaSource||null;
const supports=(target,mime)=>{const M=constructorOf(target);try{return Boolean(M?.isTypeSupported?.(mime));}catch{return false;}};

/** Appends frames to a media source and keeps the picture close behind them. */
export function createPlayer(video,target,failed){
  const source=new (constructorOf(target))(),url=target.URL.createObjectURL(source);
  let buffer=null,queue=[],codec='',waiting=true,last=-1,dead=false,started=false;
  function fail(reason){if(!dead){destroy();failed(reason);}}
  function follow(){
    const ranges=video.buffered;if(!ranges?.length)return;
    const start=ranges.start(ranges.length-1),end=ranges.end(ranges.length-1),behind=end-video.currentTime;
    if(!started||video.currentTime<start-.001||behind>JUMP){
      if(!started&&end-start<.09)return; // two frames
      started=true;video.currentTime=Math.max(start,end-LAG);video.playbackRate=1;
    }else video.playbackRate=behind>FAST?1.1:behind<LAG?1:video.playbackRate;
    if(video.paused)video.play()?.catch(()=>{});
  }
  function pump(){
    if(dead||!buffer||buffer.updating||source.readyState!=='open')return;
    try{
      if(buffer.buffered.length&&video.currentTime-buffer.buffered.start(0)>KEEP*2){buffer.remove(0,video.currentTime-KEEP);return;}
      const next=queue.shift();if(!next)return;
      if(next.codec)buffer.changeType?.(`video/mp4; codecs="${next.codec}"`);
      buffer.appendBuffer(next.bytes);
    }catch(error){fail(error?.name||'append');}
  }
  source.addEventListener('sourceopen',()=>{
    target.URL.revokeObjectURL(url);if(dead||buffer||!codec)return;
    try{buffer=source.addSourceBuffer(`video/mp4; codecs="${codec}"`);}catch{fail('codec');return;}
    buffer.addEventListener('updateend',()=>{if(dead)return;follow();pump();});buffer.addEventListener('error',()=>fail('buffer'));
    if(queue[0])delete queue[0].codec;pump();
  });
  const broken=()=>fail('decoder');video.addEventListener('error',broken);
  function destroy(){
    if(dead)return;dead=true;queue=[];video.removeEventListener('error',broken);
    if(video.src===url){video.playbackRate=1;video.removeAttribute('src');video.load?.();}
  }
  return {destroy,get started(){return started;},
    push(message){
      if(dead)return;
      // After a missing frame the following ones cannot be decoded
      if(message.key)waiting=false;else if(message.frame!==last+1)waiting=true;
      last=message.frame;
      if(waiting)return;
      if(queue.length>MAX_QUEUE){queue=[];waiting=!message.key;if(waiting)return;}
      if(message.key){
        const sets=parameterSets(message.sets);if(!sets){fail('parameter sets');return;}
        const id=[sets.codec,message.width,message.height,sets.sps.join()].join('|');
        if(id!==this.id){
          if(!supports(target,`video/mp4; codecs="${sets.codec}"`)){fail('codec');return;}
          const first=!codec;codec=sets.codec;this.id=id;queue.push({codec,bytes:initSegment(sets,message.width,message.height)});
          if(first){Object.assign(video,{muted:true,autoplay:true,playsInline:true,disableRemotePlayback:true});video.srcObject=null;video.src=url;}
        }
      }
      const bytes=mediaSegment(message.frame,message.key,message.data);if(bytes)queue.push({bytes});
      pump();
    }};
}

export class BusyError extends Error{constructor(){super('Another screen shows the live picture');this.busy=true;}}

/** Looks like a connected RTCPeerConnection. ended(reason) is told once when the picture stops by itself. */
export function openDirect({target,video,device='',takeover=false,signal=null,ended=()=>{}}){
  const {protocol,host}=target.location,query=new URLSearchParams({device,...(takeover?{takeover:'1'}:{})});
  const peer={direct:true,connectionState:'connecting',iceConnectionState:'checking',getStats:async()=>new Map(),frames:0,close(){finish('closed');}};
  let socket=null,player=null,open=true,ready,refuse,timer=null;
  const result=new Promise((resolve,reject)=>{ready=resolve;refuse=reject;});
  function finish(reason,error){
    if(!open)return;open=false;target.clearTimeout(timer);signal?.removeEventListener?.('abort',aborted);
    const shown=peer.connectionState==='connected';peer.connectionState=peer.iceConnectionState='closed';
    if(socket){socket.onmessage=socket.onclose=socket.onerror=null;try{socket.close();}catch{}}
    player?.destroy();
    if(!shown)refuse(error||Error(reason));else if(reason!=='closed')ended(reason);
  }
  const aborted=()=>finish('closed');
  if(signal?.aborted){aborted();return result;}
  signal?.addEventListener?.('abort',aborted);
  timer=target.setTimeout(()=>finish('no video'),6000);
  player=createPlayer(video,target,reason=>finish(reason));
  socket=new target.WebSocket(`${protocol==='https:'?'wss':'ws'}://${host}/ws/road_video?${query}`);socket.binaryType='arraybuffer';
  socket.onmessage=event=>{
    if(typeof event.data==='string')return;
    const message=readMessage(event.data);if(!message){finish('message');return;}
    peer.frames++;player.push(message);
    if(open&&peer.connectionState!=='connected'&&player.started){target.clearTimeout(timer);peer.connectionState=peer.iceConnectionState='connected';ready(peer);}
  };
  socket.onclose=event=>finish(event.code===4404?'no video':'connection',event.code===4409?new BusyError():null);
  return result;
}

/** window.CarrotVisionDirect: whether this screen takes the recorded video, and the way back to the other stream. */
export function createDirectVision(target){
  let peer=null,again=-Infinity,failures=0,began=0;
  const now=()=>target.performance.now();
  const chosen=()=>String(target.getWebSettingByKey?.('vision_stream_resolution',null)??target.CarrotWebSettingsState?.vision_stream_resolution??
    target.__CARROT_BOOTSTRAP__?.webSettings?.vision_stream_resolution??'')==='source';
  return {
    get supported(){return typeof target.WebSocket==='function'&&supports(target,PROBE);},
    wanted(){return chosen()&&now()>=again&&this.supported;},
    get active(){return peer?.connectionState==='connected';},
    /** What the drawing takes as the running stream of this video element. */
    streamOf:video=>peer?.connectionState==='connected'&&peer.video===video?peer:null,
    async open(options){
      try{peer=await openDirect({target,...options,ended:reason=>{failures=now()-began>20000?1:failures+1;if(reason==='decoder'||reason==='codec'||failures>=3){again=now()+PAUSE;failures=0;}options.ended?.(reason);}});}
      catch(error){if(!error.busy&&!options.signal?.aborted)again=now()+(error.message==='no video'?15000:PAUSE);throw error;}
      peer.video=options.video;began=now();return peer;
    },
  };
}
export function installDirectVision(target){target.CarrotVisionDirect??=createDirectVision(target);}
