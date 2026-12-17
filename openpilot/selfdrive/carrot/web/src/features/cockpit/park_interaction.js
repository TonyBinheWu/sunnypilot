import {createViewOrbit} from './view_orbit.js';

const clamp=(x,a,b)=>Math.min(b,Math.max(a,x));
const wrap=x=>((x+180)%360+360)%360-180;
const smooth=x=>x*x*(3-2*x);
const distance=([a,b])=>Math.hypot(a.x-b.x,a.y-b.y);
const durations={driver:760,door:680,frunk:790,trunk:950,charge:460};

// All coordinates and actuation here are exclusively for the local model.
export function createParkInteraction(root,now,repaint){
  const fingers=new Map(),motions=new Map();
  const reset=root.querySelector('[data-lens="reset"]');
  const drive=createViewOrbit();
  const driveLabel=root.querySelector('[data-drive-lens="reset"]');
  let driving=false;
  function zoomTo(value){
    if(!driving)return setZoom(value);
    if(drive.setZoom(value))driveLabel.textContent=Math.round(drive.zoom*100)+'%';
  }
  const magnify=factor=>zoomTo((driving?drive.zoom:zoom)*factor);
  let yaw=135,zoom=1,focus=null,active=false,ready=false,model=null;
  const setZoom=z=>{
    zoom=clamp(z,.65,1.85);
    reset.textContent=Math.round(zoom*100)+'%';
  };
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
    yaw=135;setZoom(1);focus=null;driving=active=ready=false;model=null;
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
    if(driving){
      const key=e.target.closest('[data-drive-lens]')?.dataset.driveLens;
      if(!key)return;
      zoomTo(key==='reset'?1:Math.round(drive.zoom*10+(key==='in'?1:-1))/10);
      repaint();
      return;
    }
    const action=e.target.closest('[data-lens]')?.dataset.lens;
    if(!active||!action)return;
    if(action==='reset'){aim(135,now());setZoom(1);}
    else setZoom(zoom*(action==='in'?1.15:1/1.15));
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
    return {yaw,zoom,parts,moving};
  }
  return {toggle,sample,clear,get driveZoom(){return drive.zoom;},resetDrive(){if(driving){zoomTo(1);repaint();}},canPreview:()=>active&&ready,destroy(){shutdown.abort();clear();}};
}
