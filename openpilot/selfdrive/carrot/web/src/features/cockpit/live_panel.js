// The parent owns only sessions explicitly started from the split Live View.
export function replaying(w) {
  return !!(w?.CarrotVisionReplay?.isActive?.() || w?.CarrotVisionReplay?.status?.()?.active);
}

export function createLivePanel(doc, getFrame) {
  const get=id=>doc.getElementById(id);
  const start=get('ccStream');
  let owner=null, failure='';
  function stop(){
    const w=owner;
    owner=null;
    if(w && w===getFrame() && !replaying(w) && w.CarrotVisionState?.active)
      void w.CarrotVisionStop?.('cockpit live view closed');
  }
  const full=get('ccLiveFull');
  function setFull(value){
    doc.body.dataset.liveFull=String(value);
    full.setAttribute('aria-pressed',String(value));
    full.textContent=value?'返回分割':'全畫面';
    get('ccHome').setAttribute('aria-label',value?'返回座艙首頁':'座艙首頁');
  }
  function select(enabled){
    setFull(false);
    if(!enabled) stop();
    failure='';
    doc.body.dataset.consoleLive=String(enabled);
  }
  function update(){
    const w=getFrame(), state=w?.CarrotVisionState;
    const replay=replaying(w);
    if(owner && (w!==owner || replay || !state?.active)) owner=null;
    const active=!!state?.active;
    const available=state?.available===true && typeof w?.CarrotVisionStart==='function';
    start.disabled=replay || (active ? !owner : !available);
    const text=active?'停止影像':'啟動影像';
    if(start.textContent!==text)start.textContent=text;
    const notice=replay?'回放中':failure || (active ? '串流已請求' : available?'尚未啟動鏡頭':'請在車機啟用 Carrot Vision');
    if(get('ccStreamState').textContent!==notice)get('ccStreamState').textContent=notice;
  }
  start.onclick=async()=>{
    const w=getFrame();
    if(doc.hidden || doc.body.dataset.consoleLive!=='true' || !w || replaying(w))return;
    if(owner){stop();update();return;}
    if(w.CarrotVisionState?.active || w.CarrotVisionState?.available!==true || !w.CarrotVisionStart)return;
    failure='';
    owner=w;
    try{await w.CarrotVisionStart({cockpitLive:true});}
    catch{if(owner===w){stop();failure='影像啟動失敗';}}
    update();
  };
  return {select,update,stop,setFull,active:()=>doc.body.dataset.consoleLive==='true'};
}
