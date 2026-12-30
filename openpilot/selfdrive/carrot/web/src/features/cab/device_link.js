// The live connection to the C3X or C4: opened again by itself. The car's own cameras cover the page for a while, the connection
// lasts longer than that and is closed only when the page stays away.
export const AWAY=180000; // ms
const BACK=2500,ANSWER=2000; // ms after a return in which the last state stays, and in which the old connection has to answer
const WATCHED=8000,SLOW=700; // ms: how far back the connection is judged, a pause that can be seen
const NAMES={mici:'C4',tizi:'C3X',tici:'C3'};
export function createDeviceLink(target,state,services){
  const now=()=>target.performance.now();
  let socket=null,guard=null,retry=null,failures=0,running=false,opened=0,heard=-Infinity,device=null;
  let leaving=null,returned=-Infinity,wasOk=false,answered=-Infinity;const gaps=[];
  function drop(){guard?.stop();guard=null;const old=socket;socket=null;if(old){old.onmessage=old.onclose=old.onerror=null;try{old.close();}catch{}}}
  function again(){
    drop();if(!running)return;
    failures++;target.clearTimeout(retry);retry=target.setTimeout(connect,Math.min(8000,400*2**Math.min(failures,5)));
  }
  function connect(){
    retry=null;if(!running||socket)return;
    let ws;const {protocol,host}=target.location;
    try{ws=new target.WebSocket(`${protocol==='https:'?'wss':'ws'}://${host}/ws/compact_state?services=${services.join(',')}`);}catch{again();return;}
    socket=ws;ws.binaryType='arraybuffer';opened=now();
    const mine=()=>socket===ws&&running;
    guard=target.CarrotCompactConnection.watch(ws,()=>{if(mine())again();},{active:mine,ping:1500,silent:5000});
    ws.onmessage=event=>{
      if(!mine())return;
      answered=now();
      try{
        if(typeof event.data==='string'){const hello=JSON.parse(event.data);if(hello.type!=='pong'&&hello.mode!=='carrot-state-v1')throw Error('protocol');guard.received();return;}
        if(event.data.byteLength>1024*1024)throw Error('size');
        for(const frame of target.CarrotVisionCompact.decodeFrames(event.data))state.accept(frame);
        guard.received();{const at=now();if(heard>-Infinity){gaps.push([at,at-heard]);while(gaps.length&&at-gaps[0][0]>WATCHED)gaps.shift();}heard=at;}if(heard-opened>20000)failures=0;
      }catch{again();}
    };
    ws.onerror=ws.onclose=()=>{if(mine())again();};
  }
  return {
    resume(){
      target.clearTimeout(leaving);const away=leaving!==null;leaving=null;
      if(running&&!away)return;
      if(away)returned=now();
      running=true;failures=0;
      const ws=socket;
      if(!ws||ws.readyState>1){target.clearTimeout(retry);drop();connect();return;}
      if(ws.readyState!==1)return;
      // Android may have stopped us meanwhile: a connection that is gone looks open until somebody asks
      const asked=now();
      try{ws.send('{"type":"ping"}');}catch{drop();connect();return;}
      target.setTimeout(()=>{if(socket===ws&&running&&leaving===null&&answered<asked){drop();connect();}},ANSWER);
    },
    /** The page is covered. for_good: it will not come back. */
    pause(for_good=false){
      const stop=()=>{leaving=null;running=false;target.clearTimeout(retry);retry=null;drop();};
      if(for_good){target.clearTimeout(leaving);stop();return;}
      if(!running||leaving!==null)return;
      wasOk=now()-heard<1500;leaving=target.setTimeout(stop,AWAY);
    },
    get device(){return device||state.get('deviceState')?.deviceType||null;},set device(value){device=value||device;},
    /** 'good', 'weak' with pauses in the last seconds, 'lost' or 'wait'. */
    quality(at){
      const {state:now_}=this.status(at);if(now_!=='ok')return now_;
      return at-heard>SLOW||gaps.some(([when,gap])=>at-when<WATCHED&&gap>SLOW)?'weak':'good';
    },
    status(at){
      const name=NAMES[this.device]||'車機',age=at-heard;
      if(age>=1500&&wasOk&&at-returned<BACK)return {state:'ok',text:name+' 已連線'};
      return age<1500?{state:'ok',text:name+' 已連線'}:age<Infinity?{state:'lost',text:name+' 連線中斷'}:{state:'wait',text:'連線中'};
    },
  };
}
