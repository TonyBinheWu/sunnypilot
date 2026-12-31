// A display state only. The source is the same live compact carState as the
// driving cluster, never a park request, a predicted stop or a replay frame.
const ease=x=>x*x*(3-2*x);
const ramp=(x,a,b)=>ease(Math.max(0,Math.min(1,(x-a)/(b-a))));
// The speed filter swings around zero for seconds after a stop, so a standing car is a hair below zero half of the time.
export const standing=speed=>Number.isFinite(speed)&&Math.abs(speed)<.1;
function freshCar(car,stamp,now){
  return car?.canValid===true && !car.canTimeout && !car._sourceInvalid &&
    Number.isFinite(stamp) && now>=stamp && now-stamp<=500 &&
    Number.isFinite(car.vEgo) && car.vEgo>-.1;
}
export function stoppedInPark(car,stamp,now){
  return freshCar(car,stamp,now)&&car.gearShifter==='park'&&standing(car.vEgo);
}

export function createParkedTransition(){
  let pending=null,started=null,last=null,reverse=null;
  function reset(){pending=started=last=reverse=null;}
  const duration=1380;
  function update(car,stamp,now,reduced=false){
    if(!freshCar(car,stamp,now)){reset();return null;}
    if(last!==null&&(stamp<last||stamp-last>500))reset();
    last=stamp;
    const driving=car.gearShifter==='drive';
    if(driving && started!==null && !reduced){
      // Retrace the curve from the last in-between pose, including quick shifts.
      if(reverse===null)reverse=now+Math.min(duration,Math.max(0,now-started));
      if(now>=reverse){reset();return null;}
    }else if(stoppedInPark(car,stamp,now)){
      if(reverse!==null){
        started=now-Math.max(0,reverse-now);
        reverse=null;
      }
      if(pending===null)pending=stamp;
      if(started===null){
        if(stamp<=pending)return null;
        started=now;
      }
      if(reduced)started=now-duration;
    }else{reset();return null;}
    const t=Math.min(1,Math.max(0,(driving?reverse-now:now-started)/duration));
    const step={orbit:ramp(t,0,.94),fade:ramp(t,.04,.55),controls:ramp(t,.72,1),done:!driving&&t===1};
    if(driving)step.returning=true;
    return step;
  }
  return {update,reset};
}

export function bindParkedPanel(doc,root,interaction){
  const overlay=doc.getElementById('kiaParked');
  const keys=overlay.querySelectorAll('button[data-part]');
  const note=doc.getElementById('parkFeedback');
  const heading=doc.getElementById('parkModel');
  // Buttons manipulate the local preview only. A door-open bit cannot identify the door.
  for(const key of keys)key.addEventListener('click',()=>{
    if(key.disabled)return;
    if(!interaction?.canPreview()){
      if(note.dataset)delete note.dataset.hint;
      note.textContent='未連接車輛控制 · 此模型不支援開合預覽';
      return;
    }
    const open=interaction.toggle(key.dataset.part);
    key.setAttribute('aria-pressed',String(open));
    if(note.dataset)delete note.dataset.hint;
    note.textContent='模型預覽 · '+key.getAttribute('aria-label')+(open?'開啟':'關閉');
  });
  let previous='';
  return (step,skin,car)=>{
    const warning=doc.getElementById('parkDoorSignal');
    if(warning)warning.hidden=!step?.done||car?.doorOpen!==true;
    const mode=!step?'drive':step.done?'park':'transition';
    if(mode!==previous||heading.textContent!==(skin?.name||'')){
      const driver=doc.getElementById('parkDriver');
      if(driver){
        const separate=skin?.id==='sorento'||skin?.id==='sorento2022';
        driver.hidden=!separate;
        overlay.dataset.sorento=String(separate);
        const door=overlay.querySelector('[data-part=door]');
        const title=separate?'其他車門':'車門';
        door.lastChild.textContent=title;
        door.setAttribute('aria-label',title);
      }
      root.dataset.parkView=mode;
      overlay.hidden=!step;
      heading.textContent=skin?.name||'';
      if(note.dataset)note.dataset.hint='true';
      note.textContent=mode==='park'?'單指旋轉 · 雙指縮放':'';
      for(const key of overlay.querySelectorAll('button')){
        key.disabled=mode!=='park';
        if(!key.hasAttribute?.('data-zoom-lock'))key.removeAttribute('aria-pressed');
      }
      interaction?.syncZoom?.(mode);
      previous=mode;
    }
    root.style.setProperty('--drive-opacity',String(1-(step?.fade||0)));
    overlay.style.opacity=String(step?.controls||0);
  };
}
