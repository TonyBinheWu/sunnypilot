// The parent owns only sessions explicitly started from the split Live View.
export function replaying(w) {
  return !!(w?.CarrotVisionReplay?.isActive?.() || w?.CarrotVisionReplay?.status?.()?.active);
}

export function createLivePanel(doc, getFrame) {
  const get=id=>doc.getElementById(id);
  const start=get('ccStream');
  const stateLabel=get('ccStreamState');
  const message=get('liveNotice');
  const active=()=>doc.body.dataset.consoleLive==='true';
  let owner=null, failure='', epoch=0, pending=false, timeout=null;
  function cancel(){
    epoch++;
    pending=false;
    clearTimeout(timeout);
    timeout=null;
  }
  function stop(){
    cancel();
    const w=owner;
    owner=null;
    if(w && w===getFrame() && !replaying(w) && w.CarrotVisionState?.active)
      void w.CarrotVisionStop?.('cockpit live view closed');
  }
  const full=get('ccLiveFull');
  function setFull(value){
    doc.body.dataset.liveFull=String(value);
    full.setAttribute('aria-pressed',String(value));
    full.textContent=value?'縮小':'全畫面';
    full.setAttribute('aria-label',value?'縮小，返回分割影像':'放大至全畫面');
    get('ccHome').setAttribute('aria-label',value?'返回座艙首頁':'座艙首頁');
  }
  function select(enabled){
    setFull(false);
    message.hidden=true;
    if(!enabled) stop();
    failure='';
    doc.body.dataset.consoleLive=String(enabled);
  }
  function update(){
    const w=getFrame(), state=w?.CarrotVisionState;
    const replay=replaying(w);
    if(owner && (w!==owner || replay || (!pending && !state?.active))) owner=null;
    if(pending && (doc.hidden || !active() || replay || !w)) cancel();
    const running=!!state?.active;
    const busy=state?.controlState==='blocked' || state?.ownership?.blocked;
    const disabled=state?.environment?.carrotVisionEnabled===0 && !state?.available;
    const available=typeof w?.CarrotVisionStart==='function';
    const notice=replay?'回放中':pending?'連線中…':running?
      busy?'鏡頭使用中':state.controlState==='live'?'即時影像':
      state.controlState==='reconnecting'?'重新連線中…':state.phase==='failed'?'影像連線失敗':'等待影像…':
      disabled?'請在車機啟用 Carrot Vision':failure || (available?'影像已停止':'影像服務未就緒');
    start.disabled=!!(replay || pending || (running ? !owner : !available));
    const text=pending?'連線中':running?'停止影像':failure || disabled?'重試':'啟動影像';
    if(start.textContent!==text)start.textContent=text;
    if(stateLabel.textContent!==notice)stateLabel.textContent=notice;
    // Keep errors and startup progress legible even with the top bar collapsed.
    message.hidden=!active() || (running ? !busy && state.controlState==='live' : !failure && !disabled && available && !pending && !replay);
    if(!message.hidden && message.textContent!==notice)message.textContent=notice;
  }

  // Opening Live View authorizes one attempt. Rendering, resizing and resuming do not.
  async function connect(){
    const w=getFrame();
    if(pending || !active() || doc.hidden || !w || replaying(w) || w.CarrotVisionState?.active)return;
    const token=++epoch;
    const current=()=>token===epoch && w===getFrame() && active() && !doc.hidden && !replaying(w);
    failure='';
    pending=true;
    timeout=setTimeout(()=>{
      if(token!==epoch)return;
      stop();
      failure='連線逾時';
      update();
    },8000);
    update();
    try {
      if(!w.CarrotVisionState?.available && typeof w.CarrotVisionSyncAvailability==='function')
        await w.CarrotVisionSyncAvailability();
      if(!current() || w.CarrotVisionState?.active)return;
      if(w.CarrotVisionState?.available!==true || typeof w.CarrotVisionStart!=='function'){
        failure=w.CarrotVisionState?.environment?.carrotVisionEnabled===0?
          '請在車機啟用 Carrot Vision':'無法確認影像服務';
        return;
      }
      owner=w;
      await w.CarrotVisionStart({cockpitLive:true});
      if(current() && !w.CarrotVisionState?.active)failure='影像未啟動';
    }catch{
      if(current()){
        if(owner===w && w.CarrotVisionState?.active)stop();
        failure='影像啟動失敗';
        update();
      }
    }finally{
      if(token===epoch){cancel();update();}
    }
  }
  start.onclick=()=>{
    if(start.disabled || !active() || doc.hidden || replaying(getFrame()))return;
    if(owner){stop();failure='';update();return;}
    return connect();
  };
  return {select,update,stop,setFull,active,connect};
}
