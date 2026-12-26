// The cockpit's home: a whole-screen map with five entries. Everything else is loaded when it is opened.
import {createCockpitState,telemetry,compactInstruments,SERVICES} from '../features/cockpit/state.js';
import {createDrivingIntent} from '../features/cockpit/driving_intent.js';
import {cockpitTraffic} from '../features/cockpit/traffic.js';
import {tireLabels} from '../features/cockpit/appearance.js';
import {vehicleLamps} from '../features/cockpit/vehicle_lamps.js';
import {createRearFraming} from '../features/cockpit/rear_framing.js';
import {createLocalMedia} from '../features/cockpit/local_media.js';
import {createVehicleSkinCache,selectedSkin} from '../features/cockpit/vehicle.js';
import {installNavKeyboard} from '../features/cockpit/nav_keyboard.js';
import {installWideNavigation,installWidePages} from '../features/cockpit/wide_pages.js';
import {createDrivingScene3D} from '../features/drive/contents/vision/hud/scene_3d.js';
import {createLaneChangePath} from '../features/drive/contents/vision/lane_change_path.js';
import {signalIndicators} from '../features/drive/contents/vision/hud/traffic_signal.js';
import {createGpuIconControl} from '../shared/web/gpu_icon.js';
import {createMapHome} from '../features/cab/map_home.js';
import {cabLayout} from '../features/cab/layout.js';
import {deviceAlert,duckedVolume} from '../features/cab/alerts.js';
import {distanceText,routeCoordinates,tripSummary,turnKind,TURN_WORDS} from '../features/cab/route.js';
import {createCabPreferences} from '../features/cab/preferences.js';
import {createDeviceLink} from '../features/cab/device_link.js';
import {createFramePoller} from '../features/cab/frames.js';
import {createLiveCamera,liveCluster} from '../features/cab/live.js';
import {createClips,markText} from '../features/cab/clips.js';
import {createAutoLive} from '../features/cab/auto_live.js';
import {createSteadyTracks} from '../features/cockpit/steady_tracks.js';
import {createVehicles} from '../features/cab/vehicles.js';

const $=id=>document.getElementById(id),body=document.body,now=()=>performance.now();
const state=createCockpitState(),prefs=createCabPreferences(window),skins=createVehicleSkinCache(window);
const link=createDeviceLink(window,state,SERVICES);
const intentFeed=createDrivingIntent((...a)=>fetch(...a));
const write=(node,text)=>{if(node.textContent!==text)node.textContent=text;};
const ICONS={right:'M6 21V11h13m-5-5 5 5-5 5',left:'M18 21V11H5m5-5-5 5 5 5',straight:'M12 21V4m-6 6 6-6 6 6',uturn:'M17 21V9a5 5 0 0 0-10 0v8m-4-4 4 4 4-4',end:'M6 21V4m0 0h12l-3 4 3 4H6',round:'M12 21v-5m0 0a5 5 0 1 0-5-5m0 0-3-3m3 3 3-3',search:'M15 15l6 6M10 17a7 7 0 1 1 0-14 7 7 0 0 1 0 14Z'};
Object.assign(ICONS,{'slight-right':'M7 21v-7l10-9m-7 0h7v7','slight-left':'M17 21v-7L7 5m7 0H7v7','sharp-right':'M6 21V8l12 9m-7 0h7v-7','sharp-left':'M18 21V8L6 17m7 0H6v-7'});

let panel='map',layout=null,paused=false,intent=null,alert=null,night=true,lastFrame=0,lastSlow=0,route={coordinates:[],instruction:null},routeBusy=false,routeNext=0,destination=null;
const map=createMapHome(document,window,{coast(){
  const car=state.get('carState');
  if(!car||!Number.isFinite(car.vEgo))return null;
  // Turn rate from the steering wheel, like the device does it. To the right is positive on the map.
  return {speed:Math.max(0,car.vEgo),yaw:Number.isFinite(car.steeringAngleDeg)?-car.vEgo*car.steeringAngleDeg*STEER_TO_CURVE:0};
}});
const STEER_TO_CURVE=Math.PI/180/(16*2.9);
$('mapPane').append(map.canvas,map.tags);

// ---- 3D view, only while it is open
let scene=null;const rear=createRearFraming(),scenePath=createLaneChangePath();
function openScene(){if(!scene){scene=createDrivingScene3D(document,window,{localScene:true});$('scenePane').prepend(scene.canvas);}}
function closeScene(){scene?.destroy();scene?.canvas.remove();scene=null;}
// ---- cameras
let camera='road',bareWhenLive=false;const autoLive=createAutoLive();
const cameraFrames=createFramePoller(window,{image:$('cameraImage'),notice:$('cameraNotice'),status:code=>{$('cameraEnable').hidden=code!==403;}}),deviceFrames=createFramePoller(window,{image:$('deviceImage'),notice:$('deviceNotice')});
// Still pictures fill the time until the live stream runs, and stay when another screen has it.
const live=createLiveCamera(document,window,$('cameraLive'),state=>{
  if(camera!=='road'||panel!=='camera')return;
  $('cameraPane').dataset.live=state;
  if(state==='live'){cameraFrames.stop();$('cameraEnable').hidden=true;if(bareWhenLive){bareWhenLive=false;bare(true);}}else cameraFrames.start('road');
},()=>intentFeed.rainbow());
$('cameraBack').onclick=()=>open('map');$('cameraSettings').onclick=()=>open('settings');
let toastTimer=0;
function toast(text){clearTimeout(toastTimer);write($('cameraToast'),text);$('cameraToast').hidden=false;toastTimer=setTimeout(()=>{$('cameraToast').hidden=true;},4000);}
$('cameraSave').onclick=async()=>{
  const button=$('cameraSave');button.disabled=true;
  try{await post('/api/clips',{});toast(markText());}catch(error){toast(markText(error.message||'error'));}
  finally{button.disabled=false;}
};
$('mapPane').addEventListener('click',()=>{if(panel==='camera')open('map');});
function bare(on){body.dataset.bare=String(on);}
$('cameraPane').addEventListener('click',event=>{if(!event.target.closest('button'))bare(body.dataset.bare!=='true');});
$('cameraEnable').onclick=async()=>{
  const button=$('cameraEnable');button.disabled=true;
  try{
    await post('/api/param_set',{name:'CarrotVisionEnabled',value:1,source:'cockpit'});
    if(Number((await json('/api/params_bulk?names=CarrotVisionEnabled')).values.CarrotVisionEnabled)!==1)throw Error();
    button.hidden=true;write($('cameraNotice'),'已開啟，鏡頭準備中…');live.retry();
  }catch{write($('cameraNotice'),'車機沒有確認，請重試');}
  finally{button.disabled=false;}
};
// ---- music, its player stays while the panel is closed
let media=null,volume=1;

function applyLayout(){
  layout=cabLayout(innerWidth,innerHeight,{edge:Number(prefs.get('edge')),text:Number(prefs.get('text'))});
  body.dataset.mode=layout.mode;body.dataset.portrait=String(layout.portrait);body.dataset.side=String(layout.side);
  const root=document.documentElement.style;root.setProperty('--u',layout.unit+'px');root.setProperty('--edge-x',layout.insetX+'px');root.setProperty('--edge-y',layout.insetY+'px');
  write($('screenSize'),`${innerWidth} × ${innerHeight}`);
}
addEventListener('resize',applyLayout);

function showMap(){$('mapPane').hidden=panel==='camera'?prefs.get('corner')!=='on':panel==='scene'&&!layout.side;}
const SHEETS={search:'要去哪裡？',music:'音樂',vehicles:'車輛設定檔',settings:'設定'};
function open(next){
  if(next===panel&&next!=='map')next='map';
  panel=next;body.dataset.panel=next;
  $('scenePane').hidden=next!=='scene';$('cameraPane').hidden=next!=='camera';
  showMap();if(next!=='camera'){bareWhenLive=false;$('cameraToast').hidden=true;}
  $('sheet').hidden=!SHEETS[next];write($('sheetTitle'),SHEETS[next]||'');
  for(const id of ['search','music','vehicles','settings'])$(id+'Panel').hidden=next!==id;
  for(const button of document.querySelectorAll('#dock button')){
    if(button.dataset.open===(next==='search'?'map':next))button.setAttribute('aria-current','page');else button.removeAttribute('aria-current');
  }
  if(next==='scene')openScene();else closeScene();
  bare(false);
  if(next==='camera')selectCamera(camera);else{cameraFrames.stop();live.stop();}
  if(next==='music'&&!media)openMusic();
  if(next==='vehicles')void vehicles.refresh();else vehicles.close();
  if(next==='settings')openTab(tab);else{deviceFrames.stop();closeAllSettings();clips.close();}
  if(next==='search')openSearch();else closeSearch();
}
for(const button of document.querySelectorAll('#dock button'))button.onclick=()=>open(button.dataset.open);
$('sheetClose').onclick=()=>open('map');$('turn').onclick=()=>open('search');$('link').onclick=()=>{open('settings');openTab('device');};

// ---- destination: the tested navigation page inside the sheet
let nav=null,navKeys=null;
function openSearch(){
  if(nav)return;
  nav=document.createElement('iframe');nav.title='目的地與最愛';nav.src='/navigation';
  nav.addEventListener('load',()=>{
    try{
      const d=nav.contentDocument;if(!d?.getElementById('query'))throw Error();
      nav.contentWindow.CarrotNavigationView?.setCockpitVisible?.(false);
      for(const href of ['/css/cockpit-navigation.css','/css/cab-navigation.css']){const l=d.createElement('link');l.rel='stylesheet';l.href=href;d.head.append(l);}
      d.documentElement.classList.toggle('cockpit-night',night);d.documentElement.style.setProperty('--u',layout.unit+'px');
      d.body.classList.add('search-open');installWideNavigation(d);navKeys=installNavKeyboard(d);navKeys?.open();
      nav.contentWindow.addEventListener('carrot-navigation-started',()=>{routeNext=0;void refreshDestination();open('map');});
    }catch{write($('sheetTitle'),'導航頁無法載入，請確認車機連線');}
  });
  $('searchPanel').append(nav);
}
function closeSearch(){navKeys?.hide();nav?.remove();nav=navKeys=null;}

function openMusic(){media=createLocalMedia($('musicPanel'));}
const audio=()=>$('musicPanel').querySelector('audio');

// ---- cameras and the device's own screen
function selectCamera(next){
  camera=next;for(const b of document.querySelectorAll('[data-camera]'))b.setAttribute('aria-pressed',String(b.dataset.camera===next));
  $('cameraEnable').hidden=true;cameraFrames.start(next);
  if(next==='road')live.start();else{live.stop();$('cameraPane').dataset.live='';}
}
for(const b of document.querySelectorAll('[data-camera]'))b.onclick=()=>selectCamera(b.dataset.camera);

// ---- settings
let tab='device',gpuIcon=null,webSettings={},allFrame=null;
const pages=[...document.querySelectorAll('#settingsPanel [data-page]')];
async function json(url,options){const r=await fetch(url,{cache:'no-store',...options});const value=await r.json().catch(()=>null);if(!r.ok||value?.ok===false)throw Error(value?.error||String(r.status));return value;}
const post=(url,value)=>json(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});
// ---- the saved vehicles, their settings change by themselves at the start of a drive
const vehicles=createVehicles(document,{button:$('vehicle'),panel:$('vehiclesPanel'),json,post});
const clips=createClips(document,window,{page:pages.find(p=>p.dataset.page==='clips'),json});
$('vehicle').onclick=()=>open('vehicles');
function openTab(next){
  tab=next;
  for(const b of document.querySelectorAll('#settingsTabs button'))b.setAttribute('aria-selected',String(b.dataset.tab===next));
  for(const p of pages)p.hidden=p.dataset.page!==next;
  $('sheet').dataset.sheetFull=String(next==='all');
  if(next==='device'){deviceFrames.start('device');void loadDevice();}else deviceFrames.stop();
  if(next==='car')void loadCar();
  if(next==='cab')void loadQuality();
  if(next==='clips')clips.open();else clips.close();
  if(next==='all')openAllSettings();else closeAllSettings();
}
for(const b of document.querySelectorAll('#settingsTabs button'))b.onclick=()=>openTab(b.dataset.tab);
async function loadDevice(){
  try{
    const [params,web]=await Promise.all([json('/api/params_bulk?names=DrivingSceneView,DeviceType'),json('/api/web_settings')]);
    webSettings=web.settings||{};showView(Number(params.values.DrivingSceneView));
    link.device=params.values.DeviceType;
    if(!gpuIcon){
      gpuIcon=createGpuIconControl(document,{labels:{title:'GPU 圖示',wheel:'方向盤圖示',both:'GPU 與方向盤圖示',together:'一起縮放',apart:'分開縮放',smaller:'縮小',larger:'放大',reset:'恢復 100%',saved:'車機已套用',failed:'車機未回應，請重試',note:'拖動時車機上的圖示會跟著變'},
        get:key=>webSettings[key],set:async values=>{webSettings=(await post('/api/web_settings',values)).settings||{};},device:()=>link.device});
      $('gpuIcon').append(gpuIcon.element);
    }else gpuIcon.update();
  }catch{write($('deviceStatus'),'無法讀取車機設定，請確認連線');}
}
function showView(value){for(const b of document.querySelectorAll('#deviceView button'))b.setAttribute('aria-pressed',String(Number(b.dataset.view)===value));}
for(const b of document.querySelectorAll('#deviceView button'))b.onclick=async()=>{
  const value=Number(b.dataset.view);write($('deviceStatus'),'正在切換…');
  try{
    await post('/api/param_set',{name:'DrivingSceneView',value,source:'cockpit'});
    const saved=Number((await json('/api/params_bulk?names=DrivingSceneView')).values.DrivingSceneView);
    if(saved!==value)throw Error();
    showView(saved);write($('deviceStatus'),'已設定，車機幾秒內更新');
  }catch{write($('deviceStatus'),'車機沒有確認，請重試');}
};
function choice(id,key,changed){
  const group=$(id),show=()=>{for(const b of group.querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.dataset.value===String(prefs.get(key))));};
  for(const b of group.querySelectorAll('button'))b.onclick=()=>{prefs.set(key,b.dataset.value);show();changed?.();};
  show();
}
choice('appearance','appearance');choice('alerts','alerts');choice('textSize','text',applyLayout);choice('edge','edge',applyLayout);choice('autoLive','autolive');choice('cornerMap','corner');
// The device encodes one stream for all screens. It takes over the size when nobody is watching.
function showQuality(value){const shown=value==='540'?'standard':value;for(const b of document.querySelectorAll('#streamQuality button'))b.setAttribute('aria-pressed',String(b.dataset.value===shown));}
async function loadQuality(){try{webSettings=(await json('/api/web_settings')).settings||{};showQuality(webSettings.vision_stream_resolution);}catch{write($('streamNote'),'無法讀取，請確認車機連線');}}
for(const b of document.querySelectorAll('#streamQuality button'))b.onclick=async()=>{
  write($('streamNote'),'正在設定…');
  try{
    webSettings=(await post('/api/web_settings',{vision_stream_resolution:b.dataset.value})).settings||{};
    if(webSettings.vision_stream_resolution!==b.dataset.value)throw Error();
    showQuality(b.dataset.value);write($('streamNote'),'已設定，下次開啟實況時套用');
  }catch{write($('streamNote'),'車機沒有確認，請重試');}
};
$('classic').onclick=()=>{location.href='/cockpit?classic=1';};
function openAllSettings(){
  if(allFrame)return;
  allFrame=document.createElement('iframe');allFrame.title='全部設定';allFrame.src='/?cockpit_embed=1';
  allFrame.addEventListener('load',()=>{let tries=0;const ready=()=>{
    try{
      const w=allFrame?.contentWindow;if(!w)return;
      if(typeof w.showPage!=='function'||!w.document.documentElement.hasAttribute('data-carrot-bootstrapped')){if(++tries<60)setTimeout(ready,200);return;}
      w.document.body.dataset.cockpitPanel='setting';
      for(const href of ['/css/cockpit-embedded.css','/css/cockpit-settings.css']){const l=w.document.createElement('link');l.rel='stylesheet';l.href=href;w.document.head.append(l);}
      const style=w.document.createElement('style');style.textContent='html:root{--app-nav-left-gap:0px;--app-nav-bottom-gap:0px;--nav-bar-height:0px;--nav-bar-height-desktop:0px;--nav-rail-width:0px}.topbar{display:none!important}';w.document.head.append(style);
      w.document.documentElement.classList.toggle('cockpit-night',night);installWidePages(w.document);
      w.showPage('setting',false,null,true);
    }catch{}
  };ready();});
  pages.find(p=>p.dataset.page==='all').append(allFrame);
}
function closeAllSettings(){allFrame?.remove();allFrame=null;}

const number=(value,unit,digits=0)=>Number.isFinite(value)?value.toFixed(digits)+' '+unit:'—';
async function loadCar(){
  const facts=$('carFacts'),rows=[];
  try{
    const v=await json('/api/vehicle/info');
    if(Number.isFinite(v.level))rows.push([v.powertrain==='electric'?'電量':'油量',Math.round(v.level*100)+' %'+(v.level_at_start?'（發動時）':'')]);
    rows.push(['小電瓶',number(v.voltage,'V',1)]);
    if(v.distance?.last?.driven)rows.push([v.distance.driving?'本次行程':'上次行程',number(v.distance.last.driven,'公里',1)],['其中輔助駕駛',number(v.distance.last.assisted,'公里',1)]);
    if(v.distance?.total)rows.push(['輔助駕駛累計',number(v.distance.total.assisted,'公里')]);
    write($('carNote'),'');
  }catch{write($('carNote'),'暫時讀不到車況');}
  const [fl,fr,rl,rr]=tireLabels(state.get('carState'));
  if([fl,fr,rl,rr].some(x=>x!=='—'))rows.push(['胎壓 前',fl+'　'+fr],['胎壓 後',rl+'　'+rr]);
  facts.replaceChildren(...rows.map(([name,value])=>{const d=document.createElement('div'),s=document.createElement('small'),b=document.createElement('b');s.textContent=name;b.textContent=value;d.append(s,b);return d;}));
}
let powerAsked=0;
$('powerOff').onclick=async()=>{
  if(now()-powerAsked>6000){powerAsked=now();write($('powerOff'),'再按一次確認');setTimeout(()=>{if(now()-powerAsked>=6000)write($('powerOff'),'關機');},6100);return;}
  powerAsked=0;$('powerOff').disabled=true;
  try{await post('/api/poweroff',{});write($('powerNote'),'車機正在關機');}catch{write($('powerNote'),'車機沒有關機，請到車機上操作');}
  write($('powerOff'),'關機');
};

// ---- route
async function refreshRoute(at){
  if(routeBusy||at<routeNext)return;
  routeBusy=true;
  try{
    const value=await json('/api/navigation/route_view');
    route={coordinates:routeCoordinates(value),instruction:value.instruction||null,id:value.route_id||0};
    map.setRoute(route.coordinates,String(route.id));
  }catch{route={coordinates:[],instruction:null};map.setRoute([],'');}
  finally{routeBusy=false;routeNext=now()+(route.coordinates.length?1000:3000);}
}
async function refreshDestination(){try{destination=(await json('/api/navigation/destination')).destination;}catch{}}

// ---- gestures on the map
{
  const points=new Map();let span=0;
  const c=map.canvas;
  c.addEventListener('pointerdown',e=>{points.set(e.pointerId,[e.clientX,e.clientY]);c.setPointerCapture?.(e.pointerId);span=0;});
  c.addEventListener('pointermove',e=>{
    const p=points.get(e.pointerId);if(!p||panel==='camera')return;
    const next=[e.clientX,e.clientY];
    if(points.size===1)map.turnBy((next[0]-p[0])/innerWidth*2.4,now());
    points.set(e.pointerId,next);
    if(points.size===2){const [a,b]=[...points.values()],d=Math.hypot(a[0]-b[0],a[1]-b[1]);if(span)map.zoomBy(d/span);span=d;}
  });
  const up=e=>{points.delete(e.pointerId);span=0;};c.addEventListener('pointerup',up);c.addEventListener('pointercancel',up);
  c.addEventListener('wheel',e=>{map.zoomBy(e.deltaY<0?1.12:1/1.12);e.preventDefault();},{passive:false});
}
$('zoomIn').onclick=()=>map.zoomBy(1.35);$('zoomOut').onclick=()=>map.zoomBy(1/1.35);$('recentre').onclick=()=>map.recentre();

// ---- ten times a second: numbers and texts
let iconShown='';
function icon(kind){if(kind===iconShown)return;iconShown=kind;$('turnIcon').innerHTML=`<path d="${ICONS[kind]||ICONS.straight}"/>`;}
function slow(at){
  const t=telemetry(state),speeds=compactInstruments(state,at),car=state.get('carState');
  intentFeed.update(!document.hidden);intent=intentFeed.read();
  void refreshRoute(at);
  const light=intent?.light,choice=prefs.get('appearance'),hour=new Date().getHours();
  night=choice==='dark'||(choice==='device'&&(light?light.night:hour<6||hour>=18));
  if(body.classList.contains('night')!==night){body.classList.toggle('night',night);for(const f of [nav,allFrame])try{f?.contentDocument?.documentElement.classList.toggle('cockpit-night',night);}catch{}}
  write($('lightSource'),light?'跟隨車機的環境亮度':'車機未提供亮度，暫依時間切換');
  const speed=intent?.speedKph??speeds.speedKph,set=intent?.cruiseKph??speeds.cruiseKph,limit=intent?.limitKph??t.limit;
  write($('speed'),Number.isFinite(speed)?String(Math.round(speed)):'—');
  $('speed').dataset.empty=String(!Number.isFinite(speed));
  if(panel==='camera'){
    const shown=liveCluster(speed,state.get('carControl'));
    $('speedArc').style.setProperty('--part',String(shown.part));$('drive').dataset.active=String(shown.active);write($('driveState'),shown.text);
  }
  write($('setLabel'),t.enabled?'設定':'未啟用');write($('setSpeed'),t.enabled&&Number.isFinite(set)?String(Math.round(set)):'—');
  document.querySelector('.cab-set').dataset.on=String(t.enabled===true);
  $('limit').hidden=!Number.isFinite(limit);if(Number.isFinite(limit))write($('limit'),String(Math.round(limit)));
  const gear={park:'P',reverse:'R',neutral:'N'}[t.gear]||'';write($('gear'),gear);
  // Navigation
  const step=route.instruction;
  if(step){
    const kind=turnKind(step);icon(kind);write($('turnDistance'),distanceText(step.distance));write($('turnText'),[TURN_WORDS[kind],step.text].filter(Boolean).join('　'));
  }else{icon('search');write($('turnDistance'),'');write($('turnText'),destination?'正在規劃路線：'+destination.place_name:'要去哪裡？');}
  $('turn').dataset.idle=String(!step);body.dataset.guiding=String(!!step);
  const trip=tripSummary(step);$('trip').hidden=!trip;
  if(trip){write($('tripArrival'),trip.arrival);write($('tripTime'),trip.time);write($('tripDistance'),trip.distance);}
  // Warnings of the device come first, then why the car slows down or waits
  alert=deviceAlert(state.get('selfdriveState'));
  const shown=prefs.get('alerts')==='on'?alert:null,full=shown?.level===3;
  $('alert').hidden=!full;if(full){write($('alert').firstElementChild,shown.title);write($('alert').lastElementChild,shown.detail);}
  const text=shown&&!full?shown:intent?.lane?{level:2,title:intent.lane,detail:''}:SLOWING.test(intent?.reason||'')?{level:1,title:intent.reason,detail:''}:null;
  $('message').hidden=!text||full;
  if(text){
    const key=text.title+'|'+text.detail;
    if($('message').dataset.key!==key){$('message').dataset.key=key;$('message').replaceChildren(text.title);if(text.detail){const s=document.createElement('small');s.textContent=text.detail;$('message').append(s);}}
    $('message').dataset.level=String(text.level);
  }
  const status=link.status(at);$('link').dataset.state=status.state;write($('linkText'),light?.tunnel?'隧道中':map.coasting?'GPS 訊號中斷':status.text);
  if(autoLive(at,{on:prefs.get('autolive')==='on',started:state.get('deviceState')?.started,home:panel==='map'})){open('camera');bareWhenLive=true;}
  clips.block(Number.isFinite(car?.vEgo)&&car.vEgo>.3);
  $('powerOff').disabled=!(t.parked===true);
  $('recentre').dataset.moved=String(map.moved);
  const player=audio();
  if(player){volume=duckedVolume(volume,alert,.1);if(Math.abs(player.volume-volume)>.005)player.volume=volume;}
  skins.refresh?.();
  if(at-destinationAt>8000){destinationAt=at;void refreshDestination();void vehicles.refresh();}
}
let destinationAt=-Infinity;
const SLOWING=/減速|煞|停|接近|切入|號誌|彎|限速|測速|路口/;

const steady=createSteadyTracks();
function traffic(at){
  const stamps={modelV2:state.stamp('modelV2'),radarState:state.stamp('radarState'),carState:state.stamp('carState')};
  return steady(cockpitTraffic(state.get('modelV2'),state.get('radarState'),stamps,at,[],state.get('carState'),intent?.corners,intent?.sceneObjects??null,intent?.signalHeads,intent?.headings,intent?.standingRadar),at);
}
function frame(at){
  if(paused||document.hidden)return;
  requestAnimationFrame(frame);
  if(at-lastSlow>=100){lastSlow=at;slow(at);}
  // 30 pictures a second are enough for a map and leave room for the box's other work
  if(at-lastFrame<(panel==='scene'?48:panel==='camera'?98:31))return; // the corner map leaves the video its time
  lastFrame=at;
  const car=state.get('carState'),model=state.get('modelV2'),tracks=traffic(at),ratio=Math.min(devicePixelRatio||1,1.5);
  if(!$('mapPane').hidden){
    const box=$('mapPane').getBoundingClientRect(),u=layout.unit,wide=layout.mode==='wide',beside=panel==='scene',corner=panel==='camera',sheet=!$('sheet').hidden;
    const place=corner?{x:.5,y:.72}:{x:beside?.5:sheet&&wide?(panel==='music'?.36:.87):wide?.56:.5,y:beside?.72:wide?.66:.62};
    const lead=state.get('radarState')?.leadOne;
    const ready=map.render(at,{width:box.width,height:box.height,ratio,tracks,model,night,speed:car?.vEgo||0,lead:lead?.status&&lead.radar?'radar:'+lead.radarTrackId:null,brake:car?.brakeLights===true,place,
      keep:corner?{left:0,right:0,top:box.height,bottom:0}:beside?{left:8,right:8,top:100*u,bottom:120*u}:{left:wide?330*u:10,right:120*u,top:wide?90*u:140*u,bottom:(wide?130:230)*u}});
    $('mapPane').dataset.ready=String(ready);
    write($('mapNotice'),ready||panel==='camera'?'':link.status(at).state==='ok'?'等待 GPS 定位':'等待車機連線');
  }else write($('mapNotice'),'');
  if(scene){
    const box=$('scenePane').getBoundingClientRect(),preview={model,radar:state.get('radarState'),tracks,signals:signalIndicators(intent),displayPath:scenePath(model)};
    // The buttons cover the lower edge: a vehicle behind has to be seen above them.
    const points=rear(tracks,at),skin=selectedSkin(skins.current(),'auto');
    scene.render(Math.round(box.width*ratio),Math.round(box.height*ratio),preview,{night,rainbow:intentFeed.rainbow(),skin,lamps:vehicleLamps(car,!car,at,skin.id),view:{bottomFraction:layout.mode==='tall'?.24:.17*Math.min(1,-(points[0]?.x||0)/8),...(points.length?{roadOverview:true,rearPoints:points}:{roadOverview:true})}});
  }
}

function resume(){if(!paused&&lastFrame)return;paused=false;link.resume();routeNext=0;if(panel==='camera')selectCamera(camera);if(panel==='settings'&&tab==='device')deviceFrames.start('device');lastFrame=1;requestAnimationFrame(frame);}
function pause(){paused=true;link.pause();intentFeed.clear();cameraFrames.stop();live.stop();deviceFrames.stop();}
document.addEventListener('visibilitychange',()=>{if(document.hidden)pause();else{paused=true;resume();}});
addEventListener('pagehide',event=>{pause();if(!event.persisted){closeScene();map.dispose();media?.dispose();}});
addEventListener('pageshow',event=>{if(event.persisted){paused=true;resume();}});
// What the Android app expects of this page
window.CarrotCockpit={layoutVersion:23,pause,resume(){paused=true;resume();},back(){
  if(panel==='search'&&navKeys?.back())return true;
  if(body.dataset.bare==='true'){bare(false);return true;}
  if(panel!=='map'){open('map');return true;}
  return false;
}};
applyLayout();open('map');void refreshDestination();resume();
