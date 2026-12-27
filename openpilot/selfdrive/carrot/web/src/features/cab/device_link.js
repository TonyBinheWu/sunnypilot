// The live connection to the C3X or C4: opened again by itself, closed while the page is not shown.
const NAMES={mici:'C4',tizi:'C3X',tici:'C3'};
export function createDeviceLink(target,state,services){
  const now=()=>target.performance.now();
  let socket=null,guard=null,retry=null,failures=0,running=false,opened=0,heard=-Infinity,device=null;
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
      try{
        if(typeof event.data==='string'){const hello=JSON.parse(event.data);if(hello.type!=='pong'&&hello.mode!=='carrot-state-v1')throw Error('protocol');guard.received();return;}
        if(event.data.byteLength>1024*1024)throw Error('size');
        for(const frame of target.CarrotVisionCompact.decodeFrames(event.data))state.accept(frame);
        guard.received();heard=now();if(heard-opened>20000)failures=0;
      }catch{again();}
    };
    ws.onerror=ws.onclose=()=>{if(mine())again();};
  }
  return {
    resume(){if(running)return;running=true;failures=0;connect();},
    pause(){running=false;target.clearTimeout(retry);retry=null;drop();},
    get device(){return device||state.get('deviceState')?.deviceType||null;},set device(value){device=value||device;},
    status(at){
      const name=NAMES[this.device]||'車機',age=at-heard;
      return age<1500?{state:'ok',text:name+' 已連線'}:age<Infinity?{state:'lost',text:name+' 連線中斷'}:{state:'wait',text:'連線中'};
    },
  };
}
