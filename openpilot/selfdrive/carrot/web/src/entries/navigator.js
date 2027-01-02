// Where to go: choosing, comparing routes, places on the way, and the guidance on a phone or computer.
// Inside the cockpit it only chooses; the cockpit itself shows the guidance.
import {createTranslator,pickLanguage} from '../features/cab/i18n.js';
import {createMapHome} from '../features/cab/map_home.js';
import {distanceText,routeCoordinates,tripSummary,turnKind,TURN_WORDS} from '../features/cab/route.js';
import {TURN_ICONS} from '../features/cab/turn_icons.js';
import {keepRoute} from '../features/cab/steady_link.js';
import {appListens,createVoice} from '../features/cab/voice.js';
import {installNavKeyboard} from '../features/cockpit/nav_keyboard.js';
import {KINDS,ROUTE_NAMES,far,icon,minutes,nameOf,onlyPlace,routeNote,samePlace,skyOf,spokenPlace} from '../features/navigator/format.js';
import {createPlanMap} from '../features/navigator/plan_map.js';

const $=id=>document.getElementById(id),body=document.body,root=document.documentElement,params=new URLSearchParams(location.search);
const embed=params.get('embed')==='1',along=params.get('view')==='along',now=()=>performance.now();
const words=createTranslator(document,$('navigator')),tr=words.tr;
let stored='';try{stored=localStorage.getItem('language')||'';}catch{}
words.use(pickLanguage('auto',[params.get('lang'),stored.replaceAll('_','-'),...(navigator.languages||[]),navigator.language].filter(Boolean)));
const zh=(ko,en)=>words.lang==='zh-tw'?globalThis.CarrotNavigationZhTw?.[en]||en:words.lang==='ko'?ko:en;
$('query').placeholder=tr('搜尋地址、店名');document.title=tr('導航');
const metric=params.get('units')!=='mi';
const write=(node,text)=>{const t=tr(text);if(node.textContent!==t)node.textContent=t;};
const el=(tag,name='',text='')=>{const n=document.createElement(tag);if(name)n.className=name;if(text)n.textContent=tr(text);return n;};
const button=(name,action,...parts)=>{const b=el('button',name);b.type='button';b.append(...parts);b.onclick=action;return b;};
const say=(target,name)=>target.dispatchEvent(new Event(name));
root.classList.toggle('along',along);
const canListen=embed&&appListens(navigator.userAgent);

/** The error keeps the code of the device: no_data, no_position, no_route. */
async function json(url,value){
  const control=new AbortController(),deadline=setTimeout(()=>control.abort(),20000);
  try{
    const r=await fetch(url,{cache:'no-store',signal:control.signal,...(value===undefined?{}:value===null?{method:'DELETE'}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)})});
    const answer=await r.json().catch(()=>null);
    if(!r.ok||!answer)throw Object.assign(Error(answer?.error||String(r.status)),{code:answer?.code||'failed'});
    return answer;
  }catch(error){throw error.code&&typeof error.code==='string'?error:Object.assign(Error('offline'),{code:'offline'});}
  finally{clearTimeout(deadline);}
}
const FAULTS={no_data:'請先下載導航資料',no_position:'還沒有 GPS 位置，可以先開始，定位後就會規劃路線',no_route:'找不到路線，請換一個地點',offline:'車機沒有回應，請確認連線',failed:'沒有完成，請再試一次'};
const fault=error=>FAULTS[error?.code]||FAULTS.failed;

// ---- size and colours
function measure(){
  const w=innerWidth,h=innerHeight,tall=w/h<1.15,text=Math.max(.8,Math.min(1.4,Number(params.get('text'))/100||1));
  root.classList.toggle('tall',tall);
  const unit=tall?Math.max(.82,Math.min(1.5,w/400)):Math.max(.5,Math.min(1.7,Math.min(h/720,w/1180)));
  root.style.setProperty('--u',Math.round(unit*Math.min(text,tall?1.12:1.2)*1000)/1000+'px');
}
addEventListener('resize',()=>{measure();draw();});measure();
const unit=()=>parseFloat(root.style.getPropertyValue('--u'))||1;
let night=params.get('night')==='1';
function light(){if(!embed){const h=new Date().getHours();night=matchMedia?.('(prefers-color-scheme:dark)').matches||h<6||h>=18;}root.classList.toggle('night',night);}
light();

// ---- state
let view='',saved={home:null,work:null,stars:[],recent:[]},old=[],active=null,start=null,electric=null,editing=false,purpose='go';
let target=null,stops=[],routes=[],chosen='fast',asked=0,results=[],kind='',moving=false,busy=false,note='',bad=false;
const status=(text='',problem=false)=>{note=text;bad=problem;$('status').hidden=!text;$('status').dataset.bad=String(problem);write($('status'),text);};
const plan=createPlanMap(window,$('planMap'),{zh,failed:on=>{if(on&&view!=='drive')$('planMap').dataset.failed='true';},select:id=>{if(view==='routes'){chosen=id;render();}}});
$('attribution').innerHTML='© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>, ODbL · <a href="https://download.geofabrik.de/asia/taiwan.html" target="_blank" rel="noopener">Geofabrik</a>';

function room(){
  if(view==='drive'||along)return {left:0,right:0,top:0,bottom:0};
  const p=$('panel').getBoundingClientRect(),keys=$('navKeyboard'),low=keys&&!keys.hidden?innerHeight-keys.getBoundingClientRect().top:0;
  return root.classList.contains('tall')?{left:0,right:0,top:0,bottom:Math.max(low,innerHeight-p.top)}:{left:p.right,right:0,top:0,bottom:low};
}
function draw(){
  if(along||view==='drive')return;
  plan.show(view==='routes'?{car:start,end:target,stops,routes:routes.map(r=>({id:r.style,coordinates:r.coordinates,text:tr(minutes(r.duration)),on:r.style===chosen})),room:room()}
    :{car:start,pins:results.map((p,i)=>({place:p,text:String(i+1),action:()=>pick(p)})),room:room()});
}

// ---- panel
function open(next){view=next;body.dataset.view=next;render();$('content').scrollTop=0;}
function head(title,sub=''){$('head').hidden=!title;if(title){write($('title'),title);$('subtitle').textContent=sub?tr(sub):'';}}
function row(place,sign,side,actions=[]){
  const {name,area}=nameOf(place),text=el('span'),b=el('b');b.textContent=name;text.append(b);
  if(area){const s=el('small');s.textContent=area;text.append(s);}
  const parts=[typeof sign==='string'?icon(document,sign):sign,text];if(side)parts.push(el('em','',side));
  const item=el('div','nv-item');item.append(button('nv-place',()=>pick(place),...parts),...actions);return item;
}
const remove=(label,action)=>{const b=button('nv-remove',action,icon(document,'x'));b.setAttribute('aria-label',tr(label));return b;};
const cost=p=>Number.isFinite(p.duration)?minutes(p.duration):Number.isFinite(p.distance_m)?far(p.distance_m,metric):Number.isFinite(p.distance)?far(p.distance,metric):'';
const kinds=()=>[electric===false?'fuel':'charge','food','cafe','parking','shop','rest'];
// Weather of the area here and where the drive ends. Without a network there is none.
let sky={},skyFor='';
const skyText=(row,when)=>row?tr(when)+' '+tr(skyOf(row.code))+' '+row.temperature+'°C'+(row.rain===null?'':' · '+tr('降雨')+' '+row.rain+'%'):'';
async function weather(){
  const route=view==='routes'?routes.find(r=>r.style===chosen):null,key=route&&target?[target.latitude.toFixed(1),target.longitude.toFixed(1),Math.round((Date.now()/1000+route.duration)/1800)].join():'here';
  if(key===skyFor)return;skyFor=key;
  try{const v=await json('/api/navigation/weather'+(route&&target?`?latitude=${target.latitude}&longitude=${target.longitude}&in=${Math.round(route.duration)}`:''));if(skyFor!==key)return;sky=route?{goal:v.weather}:{here:v.weather};render();}catch{}
}
function kindRow(){
  const line=el('div','nv-row nv-kinds');
  for(const k of kinds()){const b=button('nv-kind',()=>nearby(k),icon(document,k),document.createTextNode(tr(KINDS[k])));b.setAttribute('aria-pressed',String(kind===k));line.append(b);}
  return line;
}
function spot(which,name){
  const p=saved[which],text=el('span');text.append(el('b','',name),el('small','',p?[Number.isFinite(p.duration)?minutes(p.duration):'',Number.isFinite(p.distance)?far(p.distance,metric):''].filter(Boolean).map(tr).join('　')||nameOf(p).name:'點一下設定'));
  return button('nv-big',()=>{if(p&&!editing)pick(p);else ask(which);},icon(document,editing?'pencil':which),text);
}
function ask(what){purpose=what;results=[];kind='';$('query').value='';status();open('pick');if(embed)keyboard?.open();else $('query').focus({preventScroll:true});}
const PURPOSES={home:'選擇住家位置',work:'選擇公司位置',stop:'加停靠點'};

function render(){
  const content=$('content'),parts=[],locked=embed&&moving;
  root.classList.toggle('locked',locked||along||view==='routes'||view==='drive');
  if(locked)keyboard?.hide();
  $('panel').hidden=view==='drive';$('planMap').hidden=view==='drive'||along;$('driveMap').hidden=$('drive').hidden=$('bar').hidden=view!=='drive';
  $('foot').hidden=view!=='routes';$('star').hidden=view!=='routes'||!target;$('mapConfig').hidden=view!=='pick'||purpose!=='go'||along||!!kind;
  if($('mapConfig').hidden)$('mapConfig').open=false;
  $('clearQuery').hidden=!$('query').value;
  if(view==='pick'||view==='search'){
    head(along?'沿途加停靠點':purpose!=='go'?PURPOSES[purpose]:kind?KINDS[kind]:locked?'要去哪裡？':'',locked?'停車後可以打字搜尋':'');
    if(canListen&&!along&&!results.length&&!kind)parts.push(button('nv-add nv-voice',()=>{keyboard?.hide();try{parent.CarrotCockpit.listen();}catch{}},icon(document,'mic'),document.createTextNode(tr('用說的搜尋地點'))));
    if(along||view==='pick'&&(purpose==='go'||purpose==='stop')){
      if(purpose==='go'&&!along&&!results.length){const line=el('div','nv-row');line.append(spot('home','回家'),spot('work','公司'));parts.push(line);}
      if(!along&&purpose==='go'&&!results.length&&!kind){if(sky.here){const p=el('div','nv-weather');p.textContent=skyText(sky.here,'目前天氣');parts.push(p);}void weather();}
      parts.push(kindRow());
    }
    if(results.length){
      const list=el('div','nv-list');
      results.forEach((p,i)=>{const n=el('span','nv-number');n.textContent=String(i+1);
        const place=along?{...p,area:tr('前方 ')+tr(far(p.ahead_m,metric))}:p;
        list.append(row(place,n,along?(Number.isFinite(p.extra_s)?(p.extra_s<45?'順路':'多 '+minutes(p.extra_s)):''):cost(p)));});
      parts.push(list);
    }else if(view==='pick'&&!kind&&!along){
      const list=el('div','nv-list'),starred=saved.stars.map(p=>row(p,'star','',editing?[remove('刪除',()=>change({action:'unstar',place:onlyPlace(p)}))]:[]));
      // Favourites of the earlier page are words to search for
      for(const f of purpose==='go'?old:[]){
        const text=el('span'),b=el('b');b.textContent=f.name;text.append(b);const s=el('small');s.textContent=f.query||f.place_name||'';text.append(s);
        const item=el('div','nv-item');item.append(button('nv-place',()=>{$('query').value=f.query||f.place_name||f.name;void search();},icon(document,'star'),text),...(editing?[remove('刪除',()=>forget(f.id))]:[]));starred.push(item);
      }
      const recent=saved.recent.slice(0,embed?6:12).map(p=>row(p,'clock',cost(p),editing?[remove('刪除',()=>change({action:'forget',place:onlyPlace(p)}))]:[]));
      if(starred.length||recent.length||saved.home||saved.work){
        const line=el('div','nv-head');line.append(el('span','',recent.length?'最近去過與最愛':starred.length?'最愛':''));
        if(purpose==='go'){const edit=button('',()=>{editing=!editing;render();});edit.textContent=tr(editing?'完成':'編輯');line.append(edit);}
        parts.push(line);
      }
      list.append(...recent.slice(0,3),...starred,...recent.slice(3));parts.push(list);
      if(editing&&recent.length)parts.push(button('nv-add',()=>change({action:'forget'}),icon(document,'x'),document.createTextNode(tr('清除全部最近去過'))));
    }
    if(!along&&(active||embed)&&purpose==='go'&&view==='pick'&&active&&!results.length)parts.unshift(button('nv-add',()=>{target=active;stops=[...(active.stops||[])];chosen=active.route||'fast';void compare();},icon(document,'all'),document.createTextNode(tr('目前導航：')+nameOf(active).name)));
  }else if(view==='routes'){
    const {name,area}=nameOf(target);head(name,area);$('title').textContent=name;$('subtitle').textContent=[area,skyText(sky.goal,'抵達時')].filter(Boolean).join(' · ');void weather();
    const known=saved.stars.some(p=>samePlace(p,target));$('star').setAttribute('aria-pressed',String(known));
    for(const r of routes){
      const text=el('span'),numbers=el('span'),time=el('strong','',minutes(r.duration)),s=el('small');s.textContent=routeNote(r,words.lang);text.append(el('b','',ROUTE_NAMES[r.style]),s);numbers.append(time,el('small','',far(r.distance,metric)));
      const b=button('nv-route',()=>{chosen=r.style;render();},text,numbers);b.setAttribute('aria-pressed',String(r.style===chosen));parts.push(b);
    }
    for(const s of stops){const item=el('div','nv-item'),text=el('span','nv-place'),inner=el('span'),b=el('b');b.textContent=nameOf(s).name;inner.append(b,el('small','','停靠點'));text.append(icon(document,'plus'),inner);item.append(text,remove('移除停靠點',()=>{stops=stops.filter(o=>o!==s);void compare();}));parts.push(item);}
    const more=el('div','nv-row');if(stops.length<5)more.append(button('nv-add',()=>ask('stop'),icon(document,'plus'),document.createTextNode(tr('加停靠點'))));
    const same=active&&samePlace(active,target),unchanged=same&&(active.route||'fast')===chosen&&(active.stops||[]).length===stops.length&&stops.every((s,i)=>samePlace(s,active.stops[i]));
    if(same)more.append(button('nv-add',()=>{target=null;purpose='go';open('pick');},icon(document,'along'),document.createTextNode(tr('換目的地'))));
    parts.push(more);
    write($('footNote'),'時間依道路速限估算，沒有即時路況。');write($('go'),busy?'正在規劃路線…':unchanged?'繼續導航':same?'改走這條路線':'開始導航');$('go').disabled=busy;
  }
  content.replaceChildren(...parts);
  $('back').hidden=!embed&&view==='pick'&&purpose==='go'&&!kind;
  $('formBack').hidden=!$('head').hidden||!embed&&!(active&&view==='pick')&&view!=='search';
  draw();
}

// ---- questions to the device
async function change(value){try{saved=await json('/api/navigation/saved',value);status();}catch(error){status(fault(error),true);}render();}
async function forget(id){try{const r=await fetch('/api/navigation/favorites/'+id,{method:'DELETE'});if(!r.ok)throw Error();old=(await r.json()).favorites||[];}catch{status(FAULTS.failed,true);}render();}
async function refresh(){
  const [a,b,c,d]=await Promise.allSettled([json('/api/navigation/saved'),json('/api/navigation/destination'),json('/api/navigation/favorites'),json('/api/vehicle/info')]);
  if(a.status==='fulfilled'){saved=a.value;start=a.value.start||start;}
  if(b.status==='fulfilled')active=b.value.destination;
  if(c.status==='fulfilled')old=c.value.favorites||[];
  if(d.status==='fulfilled')electric=d.value.powertrain?d.value.powertrain==='electric':null;
  if(a.status==='rejected')status(FAULTS.offline,true);
  render();
  // The times need the roads and follow a moment later
  if(a.status==='fulfilled'&&!along)json('/api/navigation/saved?times=1').then(v=>{if(!editing){saved=v;if(view==='pick'&&!results.length)render();}}).catch(()=>{});
}
let searching=0,typing=0;
async function search(){
  const query=$('query').value.trim(),mine=++searching;clearTimeout(typing);kind='';
  if([...query].length<2){results=[];status();open('pick');return;}
  status('搜尋中…');
  try{
    const value=await json('/api/navigation/search?q='+encodeURIComponent(query));
    if(mine!==searching)return;
    results=value.results||[];status(results.length?'':'找不到，請換個寫法，或加上縣市、路名',!results.length);
  }catch(error){if(mine!==searching)return;results=[];status(fault(error),true);if(error.code==='no_data')void data();}
  open('search');
}
async function nearby(next){
  const mine=++searching;keyboard?.hide();
  if(kind===next&&!along){kind='';results=[];status();render();return;}
  kind=next;results=[];status('搜尋中…');render();
  try{
    const value=await json(`/api/navigation/nearby?kind=${next}${along?'&along=1':''}`);
    if(mine!==searching)return;results=value.results||[];status(results.length?'':along?'前方路線旁沒有找到':'附近沒有找到',!results.length);
  }catch(error){if(mine!==searching)return;status(along&&error.code==='no_route'?'目前沒有路線':fault(error),true);if(error.code==='no_data')void data();}
  render();
}
async function pick(place){
  keyboard?.hide();const p=onlyPlace(place);
  if(purpose==='home'||purpose==='work'){const spot=purpose;purpose='go';$('query').value='';results=[];kind='';open('pick');await change({action:'set',spot,place:p});void refresh();return;}
  if(along){stops=[...(active?.stops||[]),p].slice(-5);target=active;await begin();return;}
  if(purpose==='stop'){if(stops.length<5)stops=[...stops,p];purpose='go';}
  else{target=p;stops=[];chosen='fast';}
  results=[];kind='';void compare();
}
async function compare(){
  const mine=++asked;routes=[];busy=true;status('正在規劃路線…');open('routes');
  try{
    const value=await json('/api/navigation/routes',{destination:target,stops});if(mine!==asked)return;
    routes=value.routes;start=value.start;if(!routes.some(r=>r.style===chosen))chosen=routes[0].style;status();
  }catch(error){if(mine!==asked)return;status(fault(error),true);if(error.code==='no_data')void data();}
  busy=false;if(view==='routes')render();
}
async function begin(){
  busy=true;$('go').disabled=true;status('正在設定…');
  try{
    active=(await json('/api/navigation/destination',{...onlyPlace(target),route:chosen||'fast',stops:stops.map(onlyPlace)})).destination;
    status();say(window,'carrot-navigation-started');
    if(!embed){open('drive');follow.next=0;}
  }catch(error){status(fault(error),true);}
  busy=false;if(view==='routes')render();
}
$('go').onclick=begin;
$('star').onclick=()=>{const known=saved.stars.some(p=>samePlace(p,target));void change({action:known?'unstar':'star',place:onlyPlace(target)});};
$('form').addEventListener('submit',event=>{event.preventDefault();$('query').blur();void search();});
$('query').addEventListener('input',()=>{searching++;clearTimeout(typing);$('clearQuery').hidden=!$('query').value;typing=setTimeout(search,280);});
$('query').addEventListener('focus',()=>{if(view==='pick'&&kind){kind='';results=[];render();}});
$('clearQuery').onclick=()=>{$('query').value='';void search();if(!embed)$('query').focus();};
/** One step back. False: nothing left to go back to. */
function back(){
  if(keyboard?.back())return true;
  if(!$('mapConfig').hidden&&$('mapConfig').open){$('mapConfig').open=false;return true;}
  if(along)return false;
  if(view==='routes'){asked++;busy=false;status();if(embed&&active&&samePlace(active,target)||purpose==='closed')return false;target=null;open(!embed&&active?'drive':'pick');return true;}
  if(purpose==='stop'&&target){purpose='go';$('query').value='';results=[];kind='';void compare();return true;}
  if(view==='search'||kind||purpose!=='go'){purpose='go';$('query').value='';kind='';results=[];status();open('pick');return true;}
  if(!embed&&active&&view==='pick'){open('drive');return true;}
  return false;
}
// The map data has the whole panel while it is open, instead of half of it below a list that no longer fits
$('mapConfig').addEventListener('toggle',()=>{root.classList.toggle('config',$('mapConfig').open);$('mapConfig').scrollTop=0;});
$('formBack').onclick=$('back').onclick=()=>{if(!back())say(window,'carrot-navigation-closed');};

// ---- the data for searching and routing
let dataTimer=0;
async function data(begin=false){
  clearTimeout(dataTimer);
  try{
    const s=await json('/api/navigation/data',begin?{}:undefined),running=['downloading','verifying'].includes(s.stage),mb=n=>Math.round(n/1e6)+' MB';
    const was=$('dataCard').hidden;$('dataCard').hidden=s.ready&&!running||along;$('dataButton').hidden=running;$('dataButton').disabled=false;
    const problem={space:'車機儲存空間不足。',unavailable:'目前無法下載，請稍後再試。',failed:'下載未完成，請再試一次。'}[s.stage]||'';
    $('dataText').textContent=running?tr('正在下載導航資料')+(s.total?` ${mb(s.received)} / ${mb(s.total)}`:''):tr(problem)+tr('第一次使用需下載搜尋與路線資料（約 200 MB），之後不需要網路。');
    if(running)dataTimer=setTimeout(data,1500);else if(s.ready&&!was)void refresh();
  }catch{$('dataButton').disabled=false;}
}
$('dataButton').onclick=()=>{$('dataButton').disabled=true;void data(true);};

// ---- guidance on this page: the same map as in the cockpit
let map=null,route={coordinates:[],instruction:null},paused=false,lastFrame=0,voiceOn=false;const voice=createVoice(window),follow={next:0,busy:false,state:''};
try{voiceOn=localStorage.getItem('carrot-navigation-voice')==='on';}catch{}
const ROUTE_STATES={ready:'沿路線行駛',no_route:'找不到路線',no_data:'請先下載導航資料',searching:'正在規劃路線…',external:'其他導航 App 使用中，這裡的導航暫停',arrived:'已抵達',idle:'等待車機'};
async function followRoute(at){
  if(follow.busy||at<follow.next)return;follow.busy=true;
  try{
    const value=await json('/api/navigation/route_view');route=keepRoute(route,{coordinates:routeCoordinates(value),instruction:value.instruction||null,id:value.route_id||0},at,!!active);
    map?.setRoute(route.coordinates,String(route.id));
    if(!value.instruction){const d=await json('/api/navigation/destination');follow.state=d.route_state;active=d.destination;if(!active)route=keepRoute(route,null,at,false);if(!active&&view==='drive'){if(follow.state==='arrived')status('已抵達目的地');open('pick');void refresh();}}
  }catch{route=keepRoute(route,null,at,!!active);follow.state='offline';}
  finally{follow.busy=false;follow.next=now()+(route.instruction?1000:500);}
}
function guide(){
  const step=route.instruction,trip=tripSummary(step,new Date(),metric);
  const kindOf=step?turnKind(step):'straight';$('turnIcon').innerHTML=`<path d="${TURN_ICONS[kindOf]||TURN_ICONS.straight}"/>`;
  write($('turnDistance'),step?distanceText(step.distance,metric):'');write($('turnText'),step?[TURN_WORDS[kindOf],step.text].filter((t,i,all)=>t&&all.indexOf(t)===i).join('　'):follow.state==='offline'?'車機沒有回應，請確認連線':ROUTE_STATES[follow.state]||'正在規劃路線…');
  const next=step?.then;$('then').hidden=!next;if(next){const k=turnKind(next);$('then').replaceChildren(document.createTextNode(tr('接著')),Object.assign(document.createElementNS('http://www.w3.org/2000/svg','svg'),{}),document.createTextNode(tr(TURN_WORDS[k])));const s=$('then').children[0];s.setAttribute('viewBox','0 0 24 24');s.innerHTML=`<path d="${TURN_ICONS[k]||TURN_ICONS.straight}"/>`;}
  write($('arrival'),trip?.arrival||'—');write($('left'),trip?.time||'—');$('leftWay').textContent=trip?tr('剩餘 ')+tr(trip.distance):'';
  $('barVoice').setAttribute('aria-pressed',String(voiceOn));
  if(voiceOn)voice.update(step,{lang:words.lang,metric,route:route.id});
}
for(const [id,name] of [['barAll','all'],['barVoice','voice'],['barAlong','along'],['barEnd','x']])$(id).prepend(icon(document,name));
$('barAll').onclick=()=>{if(active){target=active;stops=[...(active.stops||[])];chosen=active.route||'fast';void compare();}};
$('turn').onclick=()=>$('barAll').click();
$('barVoice').onclick=()=>{voiceOn=!voiceOn;try{localStorage.setItem('carrot-navigation-voice',voiceOn?'on':'off');}catch{}if(voiceOn)voice.speak(tr('導航語音已開啟'),words.lang);else voice.stop();};
$('barAlong').onclick=()=>{target=active;stops=[...(active?.stops||[])];chosen=active?.route||'fast';ask('stop');$('query').blur();};
let endAsked=-Infinity;
$('barEnd').onclick=async()=>{
  const text=$('barEnd').lastChild;
  if(now()-endAsked>4000){endAsked=now();text.nodeValue=tr('再按一次');setTimeout(()=>{text.nodeValue=tr('結束');},4000);return;}
  endAsked=-Infinity;text.nodeValue=tr('結束');
  try{await json('/api/navigation/destination',null);active=null;route={coordinates:[],instruction:null};voice.stop();open('pick');void refresh();}catch(error){write($('mapNotice'),fault(error));}
};
function frame(at){
  if(paused)return;requestAnimationFrame(frame);
  if(view!=='drive'||at-lastFrame<40)return;lastFrame=at;
  if(!map){map=createMapHome(document,window,{coast:()=>null});$('driveMap').append(map.canvas);}
  void followRoute(at);
  if(at-(frame.slow||0)>200){frame.slow=at;guide();}
  const tall=root.classList.contains('tall'),ready=map.render(at,{width:innerWidth,height:innerHeight,ratio:Math.min(devicePixelRatio||1,1.5),night,place:{x:.5,y:tall?.6:.66},keep:{left:10,right:10,top:150*unit(),bottom:140*unit()}});
  write($('mapNotice'),ready?'':{tiles:'還沒下載離線地圖',loading:'正在載入地圖',drawing:'這台裝置無法顯示地圖'}[map.reason]||'等待 GPS 定位');
}
document.addEventListener('visibilitychange',()=>{paused=document.hidden;if(!paused){light();requestAnimationFrame(frame);}else voice.stop();});
addEventListener('pagehide',()=>{paused=true;plan.stop();map?.dispose();voice.stop();clearTimeout(dataTimer);},{once:true});

// ---- the cockpit has no keyboard of its own
const keyboard=embed&&!along?installNavKeyboard(document,{host:$('navigator'),changed:on=>{root.classList.toggle('keys',on);requestAnimationFrame(draw);}}):null;
window.CarrotNavigator={back,
  note(text){status(text,true);},
  /** Words that were spoken. A saved place is taken at once, anything else is a search to choose from. */
  find(text){
    const said=spokenPlace(text),place=said.spot&&purpose==='go'?saved[said.spot]:null;
    if(place){void pick(place);return;}
    if(said.kind){$('query').value='';void nearby(said.kind);return;}
    if(said.spot){status(said.spot==='home'?'還沒有設定住家':'還沒有設定公司',true);render();return;}
    $('query').value=said.query;void search();
  },
  setMoving(on){if(on===moving)return;moving=on;render();},
  setNight(on){night=on;root.classList.toggle('night',on);},
  snapshot:()=>({view,purpose,kind,moving,results:results.length,routes:routes.length,chosen,stops:stops.length,note,bad})};
moving=params.get('moving')==='1';
open('pick');void data();
void refresh().then(()=>{
  if(along)void nearby(kinds()[0]);
  else if(params.get('view')==='overview'&&active){target=active;stops=[...(active.stops||[])];chosen=active.route||'fast';void compare();}
  else if(!embed&&active)open('drive');
});
if(!embed)requestAnimationFrame(frame);
