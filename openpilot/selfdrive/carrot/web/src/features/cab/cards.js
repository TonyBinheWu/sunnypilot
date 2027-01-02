// The cards on the home screen. A car that does not report something has no card for it.
import {kilometres,tyre,tyreUnit} from './units.js';
const two=n=>String(n).padStart(2,'0');
export const weekTotal=days=>(days||[]).reduce((s,d)=>({driven:s.driven+d.driven,assisted:s.assisted+d.assisted,minutes:s.minutes+d.minutes,trips:s.trips+d.trips}),{driven:0,assisted:0,minutes:0,trips:0});
/** {title, value, unit, note, bar, cells, warn} or null. data: {info, car, trip, metric, tyreUnit, now} */
export function cardView(id,{info,car,trip,metric=true,tyreUnit:unit='psi',now=new Date(),device=null,gpu=null,link=null,road='',music=null}){
  const far=(km,digits=1)=>({value:kilometres(km,metric).toFixed(digits),unit:metric?'公里':'英里'});
  if(id==='trip')return trip&&{title:'抵達 '+trip.arrival,value:trip.time,note:trip.distance};
  if(id==='level')return Number.isFinite(info?.level)?{title:info.powertrain==='electric'?'電量':'油量',value:String(Math.round(info.level)),unit:'%',bar:info.level/100,note:info.level_at_start?'發動時':'',warn:info.level<12}:null;
  if(id==='tyres'){
    const cells=['fl','fr','rl','rr'].map(k=>tyre(car?.tpms?.[k],unit));
    return cells.some(Boolean)?{title:'胎壓 '+tyreUnit(unit),cells:cells.map(c=>c||{text:'—',low:false}),warn:cells.some(c=>c?.low)}:null;
  }
  // On the map only what needs a look: the tyres that are low
  if(id==='lowtyres'){
    const rows=[['fl','左前'],['fr','右前'],['rl','左後'],['rr','右後']].map(([k,name])=>[name,tyre(car?.tpms?.[k],unit)]).filter(([,c])=>c?.low);
    return rows.length?{title:'胎壓偏低',cells:rows.flatMap(([name,c])=>[{text:name,low:false},c]),warn:true}:null;
  }
  if(id==='battery')return Number.isFinite(info?.voltage)?{title:'小電瓶',value:info.voltage.toFixed(1),unit:'V',warn:info.voltage<11.9}:null;
  if(id==='distance'){const d=info?.distance?.last;return d?.driven?{title:info.distance.driving?'本次行程':'上次行程',...far(d.driven),note:'輔助 '+Math.round(100*Math.min(1,d.assisted/d.driven))+'%'}:null;}
  if(id==='week'){const w=weekTotal(info?.distance?.week);return w.driven?{title:'本週',...far(w.driven,w.driven<100?1:0),note:'輔助 '+Math.round(100*Math.min(1,w.assisted/w.driven))+'%'}:null;}
  if(id==='devtemp'){const t=Math.max(-Infinity,...(device?.cpuTempC||[]).filter(n=>Number.isFinite(n)&&n>0&&n<150));return Number.isFinite(t)?{title:'車機溫度',value:String(Math.round(t)),unit:'°C',warn:t>=88}:null;}
  if(id==='gputemp')return Number.isFinite(gpu?.temp)?{title:'顯卡溫度',value:String(Math.round(gpu.temp)),unit:'°C',warn:gpu.temp>=85}:null;
  if(id==='link')return link&&{title:'車機連線',value:{good:'良好',weak:'不穩',lost:'中斷',wait:'連線中'}[link],warn:link==='weak'||link==='lost'};
  if(id==='music')return music?.access&&music.title?{title:music.artist?.slice(0,20)||'音樂',value:music.title.length>14?music.title.slice(0,13)+'…':music.title}:null;
  if(id==='road')return road?{title:'所在道路',value:road.slice(0,16)}:null;
  if(id==='clock')return {title:'時間',value:two(now.getHours())+':'+two(now.getMinutes())};
  return null;
}
export const CARD_NAMES=Object.freeze({trip:'抵達時間',level:'電量／油量',tyres:'胎壓',battery:'小電瓶',distance:'本次行程',week:'本週',clock:'時間',road:'道路名稱',link:'連線狀況',devtemp:'車機溫度',gputemp:'顯卡溫度',music:'播放中的音樂'});

/** Draws the cards and lets them be moved while editing. room(): {bounds, taken, corner, mode} */
export function createCards(doc,target,{host,prefs,room,tr,placing}){
  const nodes=new Map();let shown='',editing=false,drag=null;
  const el=(tag,name,text='')=>{const n=doc.createElement(tag);if(name)n.className=name;if(text)n.textContent=text;return n;};
  function fill(node,view){
    const parts=[el('small','cab-card-title',tr(view.title))];
    if(view.cells){const g=el('div','cab-card-cells');for(const c of view.cells){const b=el('b','',tr(c.text));b.dataset.low=String(c.low);g.append(b);}parts.push(g);}
    else{const line=el('div','cab-card-value');line.append(el('b','',tr(view.value)));if(view.unit)line.append(el('span','',tr(view.unit)));
      if(Number.isFinite(view.bar)){const bar=el('i','cab-card-bar');const fill=el('i');fill.style.width=Math.round(100*Math.max(0,Math.min(1,view.bar)))+'%';bar.append(fill);line.append(bar);}
      parts.push(line);}
    if(view.note)parts.push(el('small','',tr(view.note)));
    node.replaceChildren(...parts);
  }
  function arrange(){
    const {bounds,taken,corner,mode}=room(),places=prefs.get('places')[mode]||{};
    const cards=[...nodes].map(([id,node])=>({id,node,w:node.offsetWidth,h:node.offsetHeight,place:places[id]||null}));
    const at=placing.placeCards(cards,bounds,taken,corner);
    for(const c of cards){const p=at[c.id];c.node.style.visibility=p?'':'hidden';if(p){c.node.style.left=p[0]+'px';c.node.style.top=p[1]+'px';}}
  }
  function down(event,id){
    if(!editing)return;
    const node=nodes.get(id);drag={id,node,x:event.clientX,y:event.clientY,left:node.offsetLeft,top:node.offsetTop,moved:false};
    node.setPointerCapture?.(event.pointerId);event.preventDefault();
  }
  function move(event){
    if(!drag)return;const dx=event.clientX-drag.x,dy=event.clientY-drag.y;
    if(!drag.moved&&Math.hypot(dx,dy)<8)return;
    drag.moved=true;drag.node.style.left=drag.left+dx+'px';drag.node.style.top=drag.top+dy+'px';
  }
  function up(){
    if(!drag)return;const {id,node,moved}=drag;drag=null;
    if(moved){
      const {bounds,mode}=room(),places=prefs.get('places'),all={...places[mode]};
      // The others keep the place they have on the screen, so that nothing jumps
      for(const [other,n] of nodes)if(n.style.visibility!=='hidden')all[other]=placing.placeOf(n.offsetLeft,n.offsetTop,n.offsetWidth,n.offsetHeight,bounds);
      all[id]=placing.placeOf(node.offsetLeft,node.offsetTop,node.offsetWidth,node.offsetHeight,bounds);
      prefs.set('places',{...places,[mode]:all});
    }else prefs.set('sizes',{...prefs.get('sizes'),[id]:{s:'m',m:'l',l:'s'}[prefs.get('sizes')[id]||'m']});
    shown='';
  }
  host.addEventListener('pointermove',move);host.addEventListener('pointerup',up);host.addEventListener('pointercancel',()=>{drag=null;shown='';});
  return {
    get editing(){return editing;},
    edit(on){editing=on;host.dataset.editing=String(on);shown='';},
    /** extra: whatever else moves the free places, e.g. the panel */
    render(data,visible,extra='',only=null){
      host.hidden=!visible;if(!visible||drag)return;
      const views=(only||prefs.get('cards')).map(id=>[id,cardView(id==='tyres'&&extra==='map'&&!editing?'lowtyres':id,data)||(editing?{title:CARD_NAMES[id],value:'—',note:'目前沒有資料'}:null)]).filter(([,v])=>v);
      const {bounds,taken}=room(),signature=JSON.stringify([views,prefs.get('sizes'),prefs.get('places'),editing,extra,bounds,taken.map(r=>[r.x,r.y,r.w,r.h].map(Math.round)),tr('時間')]);
      if(signature===shown)return;shown=signature;
      const wanted=new Set(views.map(([id])=>id));
      for(const [id,node] of nodes)if(!wanted.has(id)){node.remove();nodes.delete(id);}
      for(const [id,view] of views){
        let node=nodes.get(id);
        if(!node){node=el('div','cab-card');node.dataset.card=id;node.addEventListener('pointerdown',event=>down(event,id));host.append(node);nodes.set(id,node);}
        node.dataset.size=prefs.get('sizes')[id]||'m';node.dataset.warn=String(!!view.warn);fill(node,view);
      }
      arrange();
    },
  };
}
