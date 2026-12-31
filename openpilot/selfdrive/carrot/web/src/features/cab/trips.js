// Drives: the week, saved clips, replays of recorded drives and where the car was parked.
import {kilometres} from './units.js';
import {weekTotal} from './cards.js';
const DAYS=['一','二','三','四','五','六','日'];
export function duration(minutes){return minutes<60?minutes+' 分':Math.floor(minutes/60)+' 時 '+minutes%60+' 分';}
/** What the week page shows. */
export function weekView(week,before,metric=true,today=new Date()){
  const now=weekTotal(week),old=weekTotal(before),most=Math.max(1,...(week||[]).map(d=>d.driven)),two=n=>String(n).padStart(2,'0');
  const iso=`${today.getFullYear()}-${two(today.getMonth()+1)}-${two(today.getDate())}`,unit=metric?' 公里':' 英里',far=km=>kilometres(km,metric).toFixed(km&&km<100?1:0)+unit;
  return {facts:[['里程',far(now.driven)],['行車時間',duration(now.minutes)],['行程',now.trips+' 趟'],['輔助駕駛',now.driven?Math.round(100*Math.min(1,now.assisted/now.driven))+'%':'—'],['上週里程',far(old.driven)]],
    bars:(week||[]).map((d,i)=>({day:DAYS[i],height:Math.round(d.driven/most*100),assisted:d.driven?Math.round(Math.min(1,d.assisted/d.driven)*100):0,text:d.driven?kilometres(d.driven,metric).toFixed(0):'',today:d.date===iso}))};
}
export const mapsLink=place=>`https://www.google.com/maps/dir/?api=1&travelmode=walking&destination=${place.latitude},${place.longitude}`;
export function parkedText(place,now=Date.now()){
  if(!place?.time)return '時間不明';
  const at=new Date(place.time*1000),two=n=>String(n).padStart(2,'0'),day=new Date(now).toDateString()===at.toDateString();
  return (day?'今天':`${at.getMonth()+1}/${at.getDate()}`)+` ${two(at.getHours())}:${two(at.getMinutes())}`;
}

export function createTrips(doc,target,{panel,tabs,json,post,tr,metric,clips,taken}){
  let tab='week',open=false,moving=false,replay=null,generation=0;
  const pages=Object.fromEntries([...panel.querySelectorAll('[data-trip-page]')].map(p=>[p.dataset.tripPage,p]));
  const el=(tag,text='',name='')=>{const n=doc.createElement(tag);if(text)n.textContent=tr(text);if(name)n.className=name;return n;};
  async function week(){
    const mine=++generation,page=pages.week;
    try{
      const {distance}=await json('/api/vehicle/info');if(mine!==generation)return;
      const v=weekView(distance?.week,distance?.before,metric()),facts=el('div','','cab-facts'),bars=el('div','','cab-week');
      facts.append(...v.facts.map(([name,value])=>{const d=el('div');d.append(el('small',name),el('b',value));return d;}));
      bars.append(...v.bars.map(b=>{const d=el('div');d.dataset.today=String(b.today);const bar=el('i'),part=el('i');bar.style.height=b.height+'%';part.style.height=b.assisted+'%';bar.append(part);const room=el('span');room.append(bar);d.append(el('small',b.text),room,el('b',b.day));return d;}));
      page.replaceChildren(facts,bars,el('p','綠色是輔助駕駛的部分。從更新後開始累計，只存在車機。'));
    }catch{if(mine===generation)page.replaceChildren(el('p','暫時讀不到統計'));}
  }
  async function parked(){
    const mine=++generation,page=pages.parked;let value;
    try{value=await json('/api/cab/parked');}catch{if(mine===generation)page.replaceChildren(el('p','無法讀取，請確認車機連線'));return;}
    if(mine!==generation)return;
    const row=el('div','','cab-row'),text=el('span','記住停車位置'),keys=el('div','','cab-segments');text.append(el('small','熄火時記下位置，只存在車機。關閉會刪除位置。'));
    keys.append(...[[true,'開'],[false,'關']].map(([on,name])=>{const b=el('button',name);b.type='button';b.setAttribute('aria-pressed',String(value.on===on));
      b.onclick=async()=>{try{await post('/api/cab/parked',{on});}catch{}void parked();};return b;}));
    row.append(text,keys);const rows=[row];
    if(value.place){
      const spot=el('div','','cab-row'),label=el('span','上次停車');label.append(el('small',parkedText(value.place)));
      const go=el('a','步行導航','cab-link');go.href=mapsLink(value.place);go.target='_blank';go.rel='noopener noreferrer';spot.append(label,go);
      rows.push(spot,el('p','會在 Google 地圖開啟。離開車子前先開啟，手機離線後就讀不到車機。'));
    }else if(value.on)rows.push(el('p','下次熄火後會顯示位置'));
    page.replaceChildren(...rows);
  }
  function closeReplay(){replay?.remove();replay=null;}
  function openReplay(){
    const page=pages.replay;closeReplay();
    if(moving){page.replaceChildren(el('p','停車後可以播放'));return;}
    page.replaceChildren();replay=doc.createElement('iframe');replay.title=tr('行程回放');replay.src='/?cockpit_embed=1';
    const mine=replay;let tries=0;
    replay.addEventListener('load',function ready(){
      try{
        const w=mine.contentWindow;if(!w||mine!==replay)return;
        if(typeof w.showPage!=='function'||!w.document.documentElement.hasAttribute('data-carrot-bootstrapped')){if(++tries<60)target.setTimeout(ready,200);return;}
        w.document.body.dataset.cockpitPanel='logs';
        const l=w.document.createElement('link');l.rel='stylesheet';l.href='/css/cockpit-embedded.css';w.document.head.append(l);
        const style=w.document.createElement('style');style.textContent='html:root{--app-nav-left-gap:0px;--app-nav-bottom-gap:0px;--nav-bar-height:0px;--nav-bar-height-desktop:0px;--nav-rail-width:0px}.topbar,.nav-rail,.fab{display:none!important}html.cockpit-night .c-segmented-control__item.is-active{background:#1d6f58!important;color:#fff!important}';w.document.head.append(style);
        w.document.documentElement.classList.toggle('cockpit-night',doc.body.classList.contains('night'));
        w.showPage('logs',false,null,true);
      }catch{}
    });
    page.append(replay);
  }
  function show(next){
    tab=next;for(const b of tabs.querySelectorAll('button'))b.setAttribute('aria-selected',String(b.dataset.trip===tab));
    for(const [id,p] of Object.entries(pages))p.hidden=id!==tab;
    panel.closest?.('#sheet')?.setAttribute('data-sheet-full',String(tab==='replay'));
    closeReplay();if(tab==='clips')clips.open();else clips.close();if(tab==='taken')taken.open();else taken.close();
    if(tab==='week')void week();if(tab==='parked')void parked();if(tab==='replay')openReplay();
  }
  for(const b of tabs.querySelectorAll('button'))b.onclick=()=>show(b.dataset.trip);
  return {open(next=tab){if(open)return;open=true;show(next);},close(){if(!open)return;open=false;generation++;closeReplay();clips.close();taken.close();},
    block(next){if(next===moving)return;moving=next;clips.block(next);taken.block(next);if(open&&tab==='replay')openReplay();}};
}
