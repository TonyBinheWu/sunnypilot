const clamp=(x,a,b)=>Math.min(b,Math.max(a,x));
const wrap=x=>((x+180)%360+360)%360-180;
const smooth=x=>x*x*(3-2*x);
const distance=([a,b])=>Math.hypot(a.x-b.x,a.y-b.y);
const durations={driver:760,door:680,frunk:790,trunk:950,charge:460};

// All coordinates and actuation here are exclusively for the local model.
export function createParkInteraction(root,now,repaint){
  const fingers=new Map(),motions=new Map();
  // Persist only a user-locked magnification, never the gear or open panels.
  function lens(mode,attr,min){
    const key='carrot_cockpit_'+mode+'_zoom';
    const label=root.querySelector('['+attr+'="reset"]');
    const lock=root.querySelector('[data-zoom-lock="'+mode+'"]');
    const controls=root.querySelectorAll?.('['+attr+']')||[];
    let value=1,locked=false;
    try{
      const saved=Number(root.ownerDocument.defaultView.localStorage.getItem(key));
      if(saved>=min&&saved<=1.8){value=saved;locked=true;}
    }catch{}
    function sync(enabled=true){
      label.textContent=Math.round(value*100)+'%';
      for(const button of controls)button.disabled=!enabled||locked;
      if(mode==='park')root.dataset.parkLocked=String(locked);
      if(lock){
        lock.disabled=!enabled;
        lock.setAttribute?.('aria-pressed',String(locked));
        lock.title=locked?'解除縮放鎖定':'鎖定縮放並記住倍率';
        lock.setAttribute?.('aria-label',lock.title);
      }
    }
    function set(z){
      if(locked||!Number.isFinite(z))return;
      value=clamp(z,min,1.8);
      label.textContent=Math.round(value*100)+'%';
    }
    function toggle(){
      const next=Math.round(value*100)/100;
      try{
        const storage=root.ownerDocument.defaultView.localStorage;
        if(locked)storage.removeItem(key);
        else storage.setItem(key,String(next));
      }catch{
        const note=root.ownerDocument?.getElementById('parkFeedback');
        if(note&&mode==='park'){
          delete note.dataset.hint;
          note.textContent='無法儲存縮放，請檢查裝置儲存空間';
        }
        return;
      }
      value=next;locked=!locked;sync();
    }
    sync(mode==='drive');
    return {set,sync,toggle,get value(){return value;},get locked(){return locked;}};
  }
  const drive=lens('drive','data-drive-lens',.6);
  const park=lens('park','data-lens',.65);
  let driving=false;
  const current=()=>driving?drive:park;
  const magnify=factor=>current().set(current().value*factor);
  let yaw=135,focus=null,active=false,ready=false,model=null;
  const aim=(target,time)=>{
    focus={from:yaw,travel:wrap(target-yaw),time};
  };
  const release=()=>{
    if(!fingers.size)return;
    delete root.dataset.orbiting;
    for(const id of fingers.keys())if(root.hasPointerCapture?.(id))root.releasePointerCapture(id);
    fingers.clear();
  };
  function clear(){
    release();
    motions.clear();
    delete root.dataset.parkClose;
    yaw=135;park.set(1);focus=null;driving=active=ready=false;model=null;
  }
  const shutdown=new AbortController();
  const on=(name,fn,options={})=>root.addEventListener(name,fn,{signal:shutdown.signal,...options});
  on('pointerdown',e=>{
    if((!active&&!driving)||e.button!==0||fingers.size>=2||e.target.closest('button'))return;
    if(!driving||fingers.size)e.preventDefault();
    focus=null;
    root.setPointerCapture(e.pointerId);
    fingers.set(e.pointerId,{x:e.clientX,y:e.clientY});
  });
  on('pointermove',e=>{
    const p=fingers.get(e.pointerId);
    if(!p||(!active&&!driving))return;
    const previous=fingers.size===2?distance([...fingers.values()]):0;
    if(driving&&fingers.size===1){p.x=e.clientX;p.y=e.clientY;return;}
    const dx=e.clientX-p.x;
    if(dx||p.y!==e.clientY)root.dataset.orbiting='true';
    p.x=e.clientX;p.y=e.clientY;
    if(fingers.size===1)yaw=wrap(yaw+360*dx/Math.max(1,root.getBoundingClientRect().width));
    else if(previous>4)magnify(distance([...fingers.values()])/previous);
    repaint();
  });
  for(const name of ['pointerup','pointercancel','lostpointercapture'])on(name,e=>{
    fingers.delete(e.pointerId);
    if(!fingers.size)delete root.dataset.orbiting;
  });
  on('wheel',e=>{
    if(!active&&!driving)return;
    e.preventDefault();magnify(Math.exp(-clamp(e.deltaY,-200,200)*.0017));repaint();
  },{passive:false});
  on('click',e=>{
    if(!active&&!driving)return;
    const lens=current();
    if(e.target.closest('[data-zoom-lock]')?.dataset.zoomLock===(driving?'drive':'park')){
      lens.toggle();repaint();return;
    }
    const action=driving?e.target.closest('[data-drive-lens]')?.dataset.driveLens:e.target.closest('[data-lens]')?.dataset.lens;
    if(!action||lens.locked)return;
    if(action==='reset'){if(!driving)aim(135,now());lens.set(1);}
    else lens.set(Math.round(lens.value*10+(action==='in'?1:-1))/10);
    repaint();
  });
  function progress(key,time,instant=false){
    const m=motions.get(key);
    if(!m)return 0;
    const t=instant?1:clamp((time-m.time)/m.duration,0,1);
    return m.from+(m.to-m.from)*smooth(t);
  }
  function toggle(key){
    if(!active||!ready||!Object.hasOwn(durations,key)||(key==='driver'&&model!=='sorento'&&model!=='sorento2022'))return false;
    const time=now(),from=progress(key,time),to=motions.get(key)?.to===1?0:1;
    motions.set(key,{from,to,time,duration:Math.max(1,durations[key]*Math.abs(to-from))});
    if(key==='driver'&&fingers.size===0)aim(to?0:135,time);
    if(to&&fingers.size===0){
      if(key==='trunk'&&Math.abs(yaw)>72)aim(yaw<0?-35:35,time);
      if(key==='frunk'&&Math.abs(yaw)<97)aim(yaw<0?-135:135,time);
      if(key==='charge')aim(['ev6','ev9','ioniq5','ioniq5n'].includes(model)?-66:66,time);
      if(key==='door'&&(Math.abs(yaw)<22||Math.abs(yaw)>158))aim(110,time);
    }
    repaint();
    return !!to;
  }
  function sample(step,id,supported,instant,time){
    if(!step){
      if(model!==null)clear();
      driving=true;
      return null;
    }
    if(driving){release();driving=false;}
    if(model!==null&&id!==model)clear();
    model=id;
    active=step.done;
    ready=!!supported;
    if(!active)release();
    if(step.returning){
      focus=null;
      for(const [key,m] of motions)if(m.to===1){
        motions.set(key,{from:progress(key,time),to:0,time,duration:340});
      }
    }
    if(focus){
      const t=instant?1:clamp((time-focus.time)/650,0,1);
      yaw=wrap(focus.from+focus.travel*smooth(t));
      if(t===1)focus=null;
    }
    const parts={};
    let moving=!!focus;
    for(const [key,m] of motions){
      const value=progress(key,time,instant);
      parts[key]=value;
      if(instant||time>=m.time+m.duration){
        if(m.to===0)motions.delete(key);
        else if(instant)m.time=time-m.duration;
      }else moving=true;
    }
    if(root.dataset.parkClose!==String(park.value>=1.4))root.dataset.parkClose=String(park.value>=1.4);
    return {yaw,zoom:park.value,parts,moving};
  }
  return {toggle,sample,clear,syncZoom(mode){park.sync(mode==='park');},get driveZoom(){return drive.value;},resetDrive(){if(driving){drive.set(1);repaint();}},canPreview:()=>active&&ready,destroy(){shutdown.abort();clear();}};
}
