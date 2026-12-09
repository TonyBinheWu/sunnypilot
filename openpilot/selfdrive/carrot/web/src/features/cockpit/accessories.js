import {tireLabels} from './appearance.js';
import {createLocalMedia} from './local_media.js';
import {createVehicleInspector} from './vehicle_inspector.js';

const anchors=['bottom-left','bottom-right','top-right','top-left'];
const anchorLabels=['左下','右下','右上','左上'];
const panels={tires:'胎壓',energy:'能耗',media:'音樂'};
const icons={
  tires:'<path d="M8 4c-2 2-4 6-4 10 0 3 1 5 3 6h10c2-1 3-3 3-6 0-4-2-8-4-10M8 17h8M12 7v5m0 2v.1"/>',
  energy:'<path d="M4 6h15v12H4zM21 10v4M12 8l-3 5h4l-2 4"/>',
  media:'<path d="M9 17V5l11-2v12M9 8l11-2"/><ellipse cx="6" cy="18" rx="3" ry="2"/><ellipse cx="17" cy="16" rx="3" ry="2"/>',
  climate:'<path d="M10 13V5a2 2 0 0 1 4 0v8a4 4 0 1 1-4 0ZM12 9v6M17 6h3m-3 4h2"/>',
  seat:'<path d="m6 4 2 9c.4 2 1.5 3 3.5 3H18a2 2 0 0 1 0 4h-7c-4 0-5.6-2-6.5-5.5L3 7a2.3 2.3 0 0 1 3-3ZM14 12c-2-2 2-3 0-5m4 5c-2-2 2-3 0-5"/>',
  move:'<path d="M4 8h16M4 16h16M7 5 4 8l3 3m10 2 3 3-3 3"/>',
  fold:'<path d="m6 14 6-6 6 6"/>',
};
const icon=name=>'<svg viewBox="0 0 24 24" aria-hidden="true">'+icons[name]+'</svg>';

export function dockCorner(x,y,bounds) {
  return (y<bounds.top+bounds.height/2?'top':'bottom')+'-'+(x<bounds.left+bounds.width/2?'left':'right');
}

// Consecutive, time-stamped observations only. A dead link starts a new segment.
export function createEnergySegment() {
  let last=null, startPercent=null, metres=0;
  return (car,percent,stamp) => {
    if (!Number.isFinite(percent) || percent<0 || percent>100 || !Number.isFinite(car?.vEgo) || !Number.isFinite(stamp)) {
      last=null;startPercent=null;metres=0;return null;
    }
    if (!last || stamp<last.stamp || stamp-last.stamp>1500) {last=null;startPercent=percent;metres=0;}
    if (last && stamp>last.stamp) metres+=(Math.abs(last.speed)+Math.abs(car.vEgo))*.5*(stamp-last.stamp)/1000;
    last={stamp,speed:car.vEgo};
    return {percent,km:metres/1000,delta:percent-startPercent};
  };
}

export function createCockpitAccessories(doc) {
  const mount=doc.getElementById('panoramaCards'), dock=doc.getElementById('panoramaAccessories'), twin=doc.getElementById('panoramaTwin');
  if (!mount || !dock || !twin || !doc.defaultView || typeof mount.querySelector!=='function') return {update(){}};
  const win=doc.defaultView;
  dock.innerHTML=`<button type="button" class="accessory-dock" disabled aria-label="空調溫度，車機未提供控制" title="車機未提供空調控制">${icon('climate')}<span>空調 —</span></button>
    <button type="button" class="accessory-dock" disabled aria-label="座椅通風與加熱，車機未提供控制" title="車機未提供座椅控制">${icon('seat')}<span>座椅</span></button>
    <button type="button" class="accessory-dock" id="panoramaMusic" aria-label="開啟本機媒體">${icon('media')}<span>媒體</span></button>`;
  const card=doc.createElement('section');
  card.className='cockpit-accessory-card';
  card.setAttribute('aria-label','停靠卡片');
  card.innerHTML=`<div class="accessory-tabs" role="group" aria-label="卡片">
    ${Object.entries(panels).map(([key,text])=>'<button type="button" data-card="'+key+'" aria-label="'+text+'">'+icon(key)+'<span>'+text+'</span></button>').join('')}
    <button type="button" class="card-move" aria-label="切換停靠位置，或拖曳停靠卡片">${icon('move')}</button>
    <button type="button" class="card-fold" aria-label="收合卡片" aria-controls="accessoryContent">${icon('fold')}</button></div>
    <div id="accessoryContent">
      <section data-content="tires" aria-label="車機胎壓"><div class="accessory-wheels">${['左前','右前','左後','右後'].map((name,i)=>'<div><small>'+name+'</small><b data-wheel="'+i+'">—</b></div>').join('')}</div></section>
      <section data-content="energy" aria-label="電量與本段能耗" hidden><dl class="accessory-charge"><div><dt>車輛電量</dt><dd data-soc>—</dd></div><div><dt>本段電量變化</dt><dd data-change>—</dd></div></dl>
       <small class="energy-distance">本段觀測 <span>—</span></small></section>
      <section data-content="media" aria-label="本機媒體播放器" hidden></section>
    </div>`;
  mount.append(card);
  const media=createLocalMedia(card.querySelector('[data-content="media"]')), inspector=createVehicleInspector(twin);
  const tabs=[...card.querySelectorAll('[data-card]')], sheets=[...card.querySelectorAll('[data-content]')];
  const content=card.querySelector('#accessoryContent'), fold=card.querySelector('.card-fold'), grip=card.querySelector('.card-move');
  const wheels=[...card.querySelectorAll('[data-wheel]')];
  const soc=card.querySelector('[data-soc]'), change=card.querySelector('[data-change]'), distance=card.querySelector('.energy-distance span');
  const observeEnergy=createEnergySegment();
  let active='tires', folded=true, corner=anchors[0];
  try{
    const saved=JSON.parse(win.localStorage.getItem('cockpit_panorama_cards'));
    if (saved && Object.hasOwn(panels,saved.active)) active=saved.active;
    if (saved && typeof saved.folded==='boolean') folded=saved.folded;
    if (saved && anchors.includes(saved.corner)) corner=saved.corner;
  }catch{}
  function refresh(save) {
    card.dataset.corner=corner;
    grip.title='目前停靠'+anchorLabels[anchors.indexOf(corner)]+'，點按切換位置';
    fold.setAttribute('aria-expanded',String(!folded));
    fold.setAttribute('aria-label',folded?'展開卡片':'收合卡片');
    content.hidden=folded;
    for(const tab of tabs) tab.setAttribute('aria-pressed',String(!folded && active===tab.dataset.card));
    for(const sheet of sheets) sheet.hidden=sheet.dataset.content!==active;
    if (save) try{win.localStorage.setItem('cockpit_panorama_cards',JSON.stringify({active,folded,corner}));}catch{}
  }
  for(const tab of tabs) tab.onclick=()=>{folded=active===tab.dataset.card?!folded:false;active=tab.dataset.card;refresh(true);};
  fold.onclick=()=>{folded=!folded;refresh(true);};
  let origin=null, lastDrop=-Infinity;
  grip.addEventListener('pointerdown',e=>{
    if (e.button!==0 || !e.isPrimary) return;
    origin={id:e.pointerId,x:e.clientX,y:e.clientY};grip.setPointerCapture(e.pointerId);
  });
  grip.addEventListener('pointerup',e=>{
    if (origin?.id!==e.pointerId) return;
    if (Math.hypot(e.clientX-origin.x,e.clientY-origin.y)>=8) {
      corner=dockCorner(e.clientX,e.clientY,mount.getBoundingClientRect());lastDrop=win.performance.now();refresh(true);
    }
    origin=null;
  });
  grip.addEventListener('lostpointercapture',()=>{origin=null;});
  grip.onclick=e=>{if(e.detail && win.performance.now()-lastDrop<350) return;corner=anchors[(anchors.indexOf(corner)+1)%anchors.length];refresh(true);};
  dock.querySelector('#panoramaMusic').onclick=()=>{
    if (doc.body.dataset.panorama!=='true' && doc.body.dataset.panel!=='navigation') doc.querySelector('.dock [data-panel="navigation"]')?.click();
    if (doc.body.dataset.mapSearch==='true') doc.getElementById('searchNav')?.click();
    active='media';folded=false;refresh(true);tabs.find(tab=>tab.dataset.card==='media')?.focus();
  };
  refresh(false);
  win.addEventListener('pagehide',()=>{media.dispose();});
  const text=(node,value)=>{if(node.textContent!==value)node.textContent=value;};
  return { update({car,skin,batteryPercent,carStamp}) {
    const live=car?.canValid===true && !car.canTimeout && !car._sourceInvalid ? car : null;
    inspector.update(skin,live,carStamp);
    const energy=observeEnergy(live,batteryPercent,carStamp);
    if(!folded && active==='tires') tireLabels(live).forEach((v,i)=>text(wheels[i],v));
    if(!folded && active==='energy') {
      text(soc,energy?Math.round(energy.percent)+'%':'—');
      text(change,energy?(energy.delta>0?'+':'')+Math.round(energy.delta)+' 百分點':'—');
      text(distance,energy?energy.km.toFixed(1)+' km':'—');
    }
  }};
}
