// The cockpit's home: a whole-screen map with five entries. Everything else is loaded when it is opened.
import {createAppUpdate,parkedNow} from '../features/cab/app_update.js';
import {addSwitches,hasAppSettings,pressChoice,readChoices,settingsLink} from '../features/cab/app_settings.js';
import {createParkedTransition} from '../features/cockpit/parked_view.js';
import {createTunnelMotion} from '../features/cockpit/tunnel.js';
import {HINT_ICONS,HINT_WORDS,roadHint} from '../features/cockpit/road_facts.js';
import {sceneCamera} from '../features/cockpit/scene_camera.js';
import {createSceneVisit} from '../features/cab/scene_visit.js';
import {createCockpitState,telemetry,compactInstruments,SERVICES} from '../features/cockpit/state.js';
import {createDrivingIntent} from '../features/cockpit/driving_intent.js';
import {cockpitTraffic} from '../features/cockpit/traffic.js';
import {vehicleLamps} from '../features/cockpit/vehicle_lamps.js';
import {createRearFraming} from '../features/cockpit/rear_framing.js';
import {createLocalMedia} from '../features/cockpit/local_media.js';
import {createVehicleSkinCache,selectedSkin} from '../features/cockpit/vehicle.js';
import {paintedVehicle} from '../features/cockpit/vehicle_paint.js';
import {readWrap,SETTING} from '../features/cockpit/wrap.js';
import {createBody} from '../features/cab/body.js';
import {createWrapCenter} from '../features/cab/wrap_center.js';
import {createTouch,guess,warmUp} from '../features/cab/touch.js';
import {createLinkGuide} from '../features/cab/link_guide.js';
import {createUpdateCenter} from '../features/cab/update_center.js';
import {drawShowroom,drivingSurface,paintOptions} from '../features/cockpit/showroom.js';
import {installWidePages} from '../features/cockpit/wide_pages.js';
import {brakeDemand,createBrakeStripes,createOverhead,createViewTurn} from '../features/cockpit/overhead.js';
import {createParkHoldTest,createParkSteerTest} from '../features/cab/park_steer.js';
import {createParkingGuide} from '../features/cockpit/parking_guide.js';
import {createParkingVoice} from '../features/cockpit/parking_voice.js';
import {createNearFade,createReverseView,plainSpaces,reverseWay,sensorWords} from '../features/cockpit/reverse_view.js';
import {createBesideZones,createSlotView} from '../features/cockpit/lane_slot.js';
import {laneSign,readSurroundings,steadyCodes} from '../features/cockpit/surroundings.js';
import {pathLateral} from '../features/drive/contents/vision/hud/road_scene_style.js';
import {createDrivingScene3D} from '../features/drive/contents/vision/hud/scene_3d.js';
import {createLaneChangePath} from '../features/drive/contents/vision/lane_change_path.js';
import {signalIndicators} from '../features/drive/contents/vision/hud/traffic_signal.js';
import {createGpuIconControl} from '../shared/web/gpu_icon.js';
import {createMapHelp} from '../features/cab/map_help.js';
import {createMapHome} from '../features/cab/map_home.js';
import {cabLayout} from '../features/cab/layout.js';
import {deviceAlert,duckedVolume} from '../features/cab/alerts.js';
import {distanceText,routeCoordinates,tripSummary,turnKind,TURN_WORDS} from '../features/cab/route.js';
import {createCabPreferences} from '../features/cab/preferences.js';
import {createDeviceLink} from '../features/cab/device_link.js';
import {createDayNight,keepRoute} from '../features/cab/steady_link.js';
import {createFramePoller} from '../features/cab/frames.js';
import {createLiveCamera,liveCluster} from '../features/cab/live.js';
import {createClips,markText} from '../features/cab/clips.js';
import {createTakeoverAsk,createTakeovers,readAsk} from '../features/cab/takeovers.js';
import {createAutoLive} from '../features/cab/auto_live.js';
import {createSteadyTracks} from '../features/cockpit/steady_tracks.js';
import {parkVehicles} from '../features/cockpit/parked.js';
import {createVehicles} from '../features/cab/vehicles.js';
import {CARDS,DOCK,MAX_DOCK} from '../features/cab/preferences.js';
import {CARD_NAMES,createCards} from '../features/cab/cards.js';
import * as placing from '../features/cab/placing.js';
import {isMetric,speedIn,tyre,tyreUnit} from '../features/cab/units.js';
import {startFacts} from '../features/cab/car_facts.js';
import {createDrivers} from '../features/cab/drivers.js';
import {createTrips} from '../features/cab/trips.js';
import {arRoute,laneWords,routeSign,signShown} from '../features/cab/ar_route.js';
import {WorldPose,surePose} from '../features/drive/contents/vision/hud/osm_world.js';
import {TURN_ICONS} from '../features/cab/turn_icons.js';
import {icon as drawIcon} from '../features/navigator/format.js';
import {appTellsMusic,createNowPlaying,musicLink} from '../features/cab/now_playing.js';
import {appListens,createAppLink,createStopCalls,createVoice,listenLink} from '../features/cab/voice.js';
import {createDrivingStyle} from '../features/cab/driving_style.js';
import {createStyleCard} from '../features/cab/style_card.js';
import {createSignalKeys,sideView} from '../features/cab/signals.js';
import {createSignalArrows} from '../features/cab/signal_arrows.js';
import {createTranslator,pickLanguage} from '../features/cab/i18n.js';

const $=id=>document.getElementById(id),body=document.body,now=()=>performance.now();
const state=createCockpitState(),prefs=createCabPreferences(window,layout=>drivers.save(layout)),skins=createVehicleSkinCache(window);
const link=createDeviceLink(window,state,SERVICES);
const intentFeed=createDrivingIntent((...a)=>fetch(...a)),dayNight=createDayNight();
const askApp=createAppLink(window);
const touch=createTouch(document,window);
const words=createTranslator(document,$('cab')),tr=words.tr;
const write=(node,text)=>{const t=tr(text);if(node.textContent!==t)node.textContent=t;};
let info=null,infoAt=-Infinity;
const metric=()=>isMetric(prefs.get('units'),info?.metric);
const ICONS=TURN_ICONS;

let routeState='idle';
let position=null,panel='map',layout=null,paused=false,intent=null,alert=null,night=true,lastFrame=0,lastSlow=0,route={coordinates:[],instruction:null},routeBusy=false,routeNext=0,destination=null;
const map=createMapHome(document,window,{coast(){
  const car=state.get('carState');
  if(!car||!Number.isFinite(car.vEgo))return null;
  // Turn rate from the steering wheel, like the device does it. To the right is positive on the map.
  return {speed:Math.max(0,car.vEgo),yaw:Number.isFinite(car.steeringAngleDeg)?-car.vEgo*car.steeringAngleDeg*STEER_TO_CURVE:0};
}});
const STEER_TO_CURVE=Math.PI/180/(16*2.9);
$('mapPane').append(map.canvas,map.spots,map.posts,map.tags);

// ---- 3D view, only while it is open
let scene=null,sceneFrames=0,swing=null,swingFrom=null,swingClock=0,swingAt=0,swingCar=null,swingSeen=-Infinity;const rear=createRearFraming(),scenePath=createLaneChangePath();
const parking=createParkedTransition(),tunnelMotion=createTunnelMotion(),visit=createSceneVisit(),calm=window.matchMedia?.('(prefers-reduced-motion: reduce)');
/** The way of the view around our own car. Late pictures and short gaps of a weak link pause it, they do not start it again. */
function swingView(car,at){
  if(car?.canValid===true&&!car.canTimeout&&at-state.stamp('carState')<500){swingCar=car;swingSeen=at;}
  else if(at-swingSeen>3000)swingCar=null;
  swingClock+=Math.min(100,Math.max(0,at-swingAt));swingAt=at;
  return parking.update(swingCar,swingClock,swingClock,calm?.matches===true);
}
let sceneLeaving=null;
function openScene(){clearTimeout(sceneLeaving);sceneLeaving=null;if(!scene){scene=createDrivingScene3D(document,window,{localScene:true,look:'device'});sceneFrames=0;$('scenePane').dataset.ready='false';$('scenePane').prepend(scene.canvas);}}
const nearFade=createNearFade();let nearAt=0;
const reverseView=createReverseView(),overhead=createOverhead(),viewTurn=createViewTurn(),brakeStripes=createBrakeStripes();let stripes=null,movedAt=0,slot=null;const slotView=createSlotView(),besideZones=createBesideZones();let zones=[];
/** Left for another page the 3D view is kept for two minutes: making it again takes a slow phone half a second. */
function leaveScene(){
  overhead.reset();reverseView.reset();$('reverseNote').hidden=true;viewTurn.home();parking.reset();swing=swingFrom=null;
  if(scene&&!sceneLeaving)sceneLeaving=setTimeout(closeScene,120000);
}
function closeScene(){clearTimeout(sceneLeaving);sceneLeaving=null;leaveScene();clearTimeout(sceneLeaving);sceneLeaving=null;scene?.destroy();scene?.canvas.remove();scene=null;}
/** After the page itself is on the screen. */
const afterPaint=run=>requestAnimationFrame(()=>setTimeout(run,0));
// ---- cameras
let camera='road',bareWhenLive=false;const autoLive=createAutoLive();
const cameraFrames=createFramePoller(window,{image:$('cameraImage'),notice:$('cameraNotice'),tr,status:code=>{$('cameraEnable').hidden=code!==403;}}),deviceFrames=createFramePoller(window,{image:$('deviceImage'),notice:$('deviceNotice'),tr});
// Still pictures fill the time until the live stream runs, and stay when another screen has it.
const live=createLiveCamera(document,window,$('cameraLive'),state=>{
  if(camera!=='road'||panel!=='camera')return;
  $('cameraPane').dataset.live=state;
  if(state==='live'){cameraFrames.stop();$('cameraEnable').hidden=true;if(bareWhenLive){bareWhenLive=false;bare(true);}}else cameraFrames.start('road');
},()=>intentFeed.rainbow()||prefs.get('path')==='rainbow'&&state.get('carControl')?.latActive===true,nextTurn,routeOnRoad);
// ---- where the car is on its route, while the live picture shows the way
const ROUGH={remembered:'上次停車位置',direction:'起步後校正方向'};
const routePose=new WorldPose();let poseNext=0,poseBusy=false;
async function readPose(at){
  if(poseBusy||at<poseNext)return;poseBusy=true;poseNext=at+400;
  try{routePose.accept(surePose((await json('/api/navigation/scene')).pose),now());}catch{routePose.accept(null,now());}finally{poseBusy=false;}
}
/** What the plate of the next turn says, and how far it is. */
function nextSign(at){
  const step=route.instruction;if(!step||!(step.distance>=0))return null;
  const speed=state.get('carState')?.vEgo||0,left=Math.max(0,step.distance-Math.max(0,at-route.at)/1000*speed);
  const sign=routeSign(step,left,roadHint(intentFeed.facts()?.hint),Object.values(TURN_WORDS));
  return signShown(sign,left,speed)?{...sign,distance:left,far:tr(distanceText(left,metric()))}:null;
}
/** The next turn in metres from the car for the live picture and the 3D view: its plate, and close to it the way it goes. */
let roadRoute=null,roadRouteAt=-Infinity;
function routeOnRoad(){
  const at=now();if(at-roadRouteAt<90)return roadRoute;
  roadRouteAt=at;roadRoute=null;
  const step=route.instruction,speed=state.get('carState')?.vEgo||0;
  if(prefs.get('arrows')!=='on'||!step||route.coordinates.length<2)return null;
  const sign=nextSign(at);
  if(!(step.distance>=0&&step.distance<=Math.max(150,speed*11)))return roadRoute=sign&&{side:sign.side,sign};
  void readPose(at);const view=routePose.step(at);if(!view)return null;
  const side=turnKind(step),found=arRoute(route.coordinates.map(([lon,lat])=>routePose.local(lat,lon)),view,Math.max(0,step.distance-(at-route.at)/1000*speed),Math.abs(speed*(state.get('carState')?.steeringAngleDeg||0)*STEER_TO_CURVE)>.07);
  return roadRoute=found&&{...found,side:side.endsWith('left')?'left':side.endsWith('right')?'right':'',sign};
}
/** The arrow to the side: only close to the turn. */
function nextTurn(){
  const step=route.instruction,speed=state.get('carState')?.vEgo||0;
  if(prefs.get('arrows')!=='on'||!step||!(step.distance>=0&&step.distance<=Math.max(120,speed*9)))return null;
  const kind=turnKind(step);return kind.endsWith('left')?'left':kind.endsWith('right')?'right':null;
}
$('cameraBack').onclick=()=>open('map');$('cameraSettings').onclick=()=>openSettings();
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
  body.dataset.mode=layout.mode;body.dataset.ultra=String(layout.ultra);body.dataset.speed=prefs.get('speed');body.dataset.drive=prefs.get('side');body.dataset.accent=prefs.get('accent');
  document.documentElement.style.setProperty('--entries',String(prefs.get('dock').length));
  body.dataset.portrait=String(layout.portrait);
  const root=document.documentElement.style;root.setProperty('--u',layout.unit+'px');root.setProperty('--edge-x',layout.insetX+'px');root.setProperty('--edge-y',layout.insetY+'px');
  write($('screenSize'),`${innerWidth} × ${innerHeight}`);
}
addEventListener('resize',applyLayout);

// Until the first picture of the 3D view the map stays below it
function showMap(){$('mapPane').hidden=panel==='camera'?prefs.get('corner')!=='on':panel==='scene'&&sceneFrames>=SCENE_READY;}
const SCENE_READY=4;
const SHEETS={search:' ',music:'音樂',trips:'行程',signal:'方向燈',welcome:'選擇你的座艙',vehicles:'車輛設定檔',account:'FormosaLink',update:'軟體更新',settings:'設定',hub:'設定'};
function open(next){
  if(next==='car'){open('settings');openTab('car');return;} // the vehicle page of the settings has its own button
  if(next===panel&&next!=='map')next='map';
  endEditing();
  panel=next;body.dataset.panel=next;
  $('scenePane').hidden=next!=='scene';$('cameraPane').hidden=next!=='camera';
  showMap();if(next!=='camera'){bareWhenLive=false;$('cameraToast').hidden=true;}
  $('sheet').hidden=!SHEETS[next];write($('sheetTitle'),SHEETS[next]||'');
  $('sheet').dataset.sheetFull='false';
  for(const id of ['search','music','trips','signal','welcome','vehicles','account','update','settings','hub'])$(id+'Panel').hidden=next!==id;
  for(const button of document.querySelectorAll('#dock button')){
    if(button.dataset.open===(next==='search'?'map':['hub','account','update'].includes(next)?'settings':next))button.setAttribute('aria-current','page');else button.removeAttribute('aria-current');
  }
  if(next==='scene')openScene();else leaveScene();
  showMap();
  bare(false);
  if(next==='camera')afterPaint(()=>{if(panel==='camera')selectCamera(camera);});else{cameraFrames.stop();live.stop(true);}
  if(next==='music'&&!media)openMusic();
  if(next==='vehicles')void vehicles.refresh();else vehicles.close();
  if(next==='account')linkGuide.show();else linkGuide.close();
  if(next==='update')updates.show();else updates.close();
  if(wraps.open)wraps.shut();
  if(next==='settings')openTab(tab);else{deviceFrames.stop();closeAllSettings();}
  if(next==='trips')trips.open();else trips.close();
  if(next==='signal'){signalKeys.open();void drivingStyle.read();}else signalKeys.close();
  if(next==='search')openSearch();else closeSearch();
}
// The app's own screens for the settings lie over this page. A browser and an older app open the panel of the page.
const appSettings=hasAppSettings(navigator.userAgent),openSettings=()=>{if(appSettings)location.href=settingsLink(night);else open('settings');};
for(const button of document.querySelectorAll('#dock button'))button.onclick=()=>open(button.dataset.open==='settings'?'hub':button.dataset.open);
// What is behind the key of the settings: one page of large keys, the newest first
const DOORS={wrap:()=>{open('map');void openWraps();},account:()=>open('account'),update:()=>open('update'),car:()=>open('car'),signal:()=>open('signal'),cab:()=>{if(appSettings)openSettings();else{open('settings');openTab('cab');}},device:()=>{open('settings');openTab('device');},all:()=>{if(appSettings)openSettings();else{open('settings');openTab('all');}}};
for(const b of document.querySelectorAll('#hubPanel [data-door]'))b.onclick=()=>DOORS[b.dataset.door]();
$('sheetClose').onclick=()=>open('map');$('turn').onclick=()=>navigate(destination?'overview':'pick');$('link').onclick=()=>{open('settings');openTab('device');};

// ---- where to go, compare routes and stops on the way: the navigation page over the map
let nav=null,navView='pick';
const navigator2=()=>{try{return nav?.contentWindow?.CarrotNavigator||null;}catch{return null;}};
const driving=()=>{const v=state.get('carState')?.vEgo;return Number.isFinite(v)&&v>.3;};
function openSearch(){
  if(nav)return;
  nav=document.createElement('iframe');nav.title='導航';
  nav.src='/navigation?'+new URLSearchParams({embed:1,view:navView,lang:words.lang,night:night?1:0,units:metric()?'km':'mi',text:prefs.get('text'),moving:driving()?1:0});
  nav.addEventListener('load',()=>{
    try{
      const w=nav.contentWindow;if(!w.document.getElementById('navigator'))throw Error();
      w.addEventListener('carrot-navigation-started',()=>{routeNext=0;void refreshDestination();open(guideFrom);});
      w.addEventListener('carrot-navigation-closed',()=>open(guideFrom));
    }catch{open('map');write($('mapNotice'),'導航頁無法載入，請確認車機連線');}
  });
  $('searchPanel').append(nav);
}
function closeSearch(){nav?.remove();nav=null;navView='pick';}
// Back to the live picture when the places on the way were asked for there
let guideFrom='map';
function navigate(view){guideFrom=panel==='camera'?'camera':'map';if(panel==='search')open('map');navView=view;body.dataset.nav=view;open('search');}

// ---- the bar with the arrival while a route is driven
for(const [id,name] of [['tripAll','all'],['tripVoice','voice'],['tripAlong','along'],['tripEnd','x'],['tripMore','more'],['tripBack','all'],['mapAll','all']])$(id)?.prepend(drawIcon(document,name));
let endAsked=-Infinity,menuUntil=-Infinity;
$('tripAll').onclick=$('mapAll').onclick=()=>navigate('overview');$('tripAlong').onclick=()=>{if(panel==='search'&&navView==='along')open(guideFrom);else navigate('along');};
$('tripVoice').onclick=()=>{const on=prefs.get('voice')!=='on';prefs.set('voice',on?'on':'off');if(!on)voice.stop();};
$('tripMore').onclick=()=>{menuUntil=now()+9000;};
$('tripEnd').onclick=async()=>{
  const text=$('tripEnd').querySelector('span');
  if(now()-endAsked>4000){endAsked=now();write(text,'再按一次');setTimeout(()=>{if(now()-endAsked>=4000)write(text,'結束');},4050);return;}
  endAsked=-Infinity;write(text,'結束');
  try{await json('/api/navigation/destination',{method:'DELETE'});destination=null;route={coordinates:[],instruction:null};map.setRoute([],'');voice.stop();routeNext=now()+2500;}
  catch{toast('車機沒有確認，請重試');}
};

// Home and work are one touch away while there is no route. The ways there are shown first
let spotsNext=0;
async function readSpots(at){
  if(at<spotsNext)return;spotsNext=at+30000;
  try{const v=await json('/api/navigation/saved');for(const b of document.querySelectorAll('#quickPlaces button'))b.hidden=!v[b.dataset.spot];}catch{}
}
for(const b of document.querySelectorAll('#quickPlaces button')){b.prepend(drawIcon(document,b.dataset.spot));b.onclick=()=>window.CarrotCockpit.heard(b.dataset.spot);}
const mapHelp=createMapHelp(window,{box:$('mapHelp'),json,post,tr,open(view){if(view==='maps'){open('settings');openTab('all');}else open(view);}});
/** The arrows for the lamps stand in the bar of the route on the map, over the entries elsewhere. */
function placeSignalBar(inside){
  const bar=$('signalBar'),trip=$('tripBar');if((bar.parentNode===trip)===inside)return;
  if(inside)trip.insertBefore(bar,trip.lastElementChild);else $('dock').before(bar);
}
// The app tells what the streaming apps play, only while it is on the screen
const nowPlaying=appTellsMusic(navigator.userAgent)?createNowPlaying($('nowPlaying'),{ask:askApp,write,tr}):null;$('nowPlaying').hidden=!nowPlaying;
let musicWanted=false,musicDrawn=0;
function followMusic(at){
  if(!nowPlaying)return;
  const wanted=!paused&&(panel==='music'||panel==='camera'&&prefs.get('live').includes('music')||(panel==='map'||panel==='scene')&&prefs.get('cards').includes('music'));
  if(wanted!==musicWanted){musicWanted=wanted;askApp(musicLink(wanted?'on':'off'));}
  if(panel==='music'&&at-musicDrawn>500){musicDrawn=at;nowPlaying.draw();}
}
// Our own car as it was chosen on the vehicle page: model, color, finish and graphics
let carChoice={model:'auto',color:'white',wrap:null},carNext=0,deviceType='mici';
async function readCar(){
  if(now()<carNext)return;carNext=now()+20000;
  try{deviceType=(await json('/api/params_bulk?names=DeviceType')).values?.DeviceType||deviceType;}catch{}
  try{const s=(await json('/api/web_settings')).settings||{};carChoice={model:s.vision_vehicle_model||'auto',color:s.vision_vehicle_color||'white',wrap:readWrap(s[SETTING])};}catch{}
}
/** The paint of the lines beside us as the car reports it, while it belongs to this picture of the model. */
function laneCodes(car,model,at){
  const seen=Number(car?.laneLineInfoMonoTime),eof=Number(model?.timestampEof);
  return car?.canValid&&!car.canTimeout&&seen>0&&eof>0&&Math.abs(eof-seen)<25e7&&at-state.stamp('carState')<500?[null,car.leftLaneLine,car.rightLaneLine,null]:[];
}
function ownSkin(){
  const stored=key=>{try{return localStorage.getItem(key);}catch{return null;}};
  return Object.assign(paintedVehicle(selectedSkin(skins.current(),carChoice.model),carChoice.color),paintOptions(stored('carrot_showroom_finish'),stored('carrot_showroom_livery')),carChoice.wrap?{wrap:carChoice.wrap}:null);
}
function openMusic(){media=createLocalMedia($('localMusic'));}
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
const vehicles=createVehicles(document,{button:$('vehicle'),panel:$('vehiclesPanel'),json,post,tr});
const clips=createClips(document,window,{page:document.querySelector('[data-trip-page=clips]'),json,tr});
const taken=createTakeovers(document,window,{page:document.querySelector('[data-trip-page=taken]'),json,post,tr,speed:v=>Math.round(speedIn(v,metric()))+(metric()?' km/h':' mph')});
const trips=createTrips(document,window,{panel:$('tripsPanel'),tabs:$('tripTabs'),json,post,tr,metric,clips,taken});
const takeoverAsk=createTakeoverAsk(document,window,{box:$('takeoverAsk'),post,tr});
const stopCalls=createStopCalls(),paramRows=[...document.querySelectorAll('[data-param]')];let lastSign=null;
const drivingStyle=createDrivingStyle(document,[...document.querySelectorAll('[data-driving]')],{json,post,tr});
const styleCard=createStyleCard(document,{drive:$('drive'),card:$('styleCard'),style:drivingStyle,tr,more:()=>open('signal')});
const signalKeys=createSignalKeys(window,{keys:[...document.querySelectorAll('#signalPanel [data-side]')],say:text=>write($('signalStatus'),text),json,post});
const signalArrows=createSignalArrows(window,{bar:$('signalBar'),json,post,tr,metric});
const drivers=createDrivers(window,{prefs,json,post,changed:()=>applyChoices()});
const voice=createVoice(window,askApp);
$('vehicle').onclick=()=>open('vehicles');
// ---- the car in our colors, the account for the phone, and updates. All three are on the page of the vehicle
const stands=()=>parkedNow(state.get('carState'),state.get('deviceState'));
const wraps=createWrapCenter(document,window,{root:$('wrapPanel'),json,post,tr,found:()=>skins.current().id,held:()=>driving()?'請先停妥車輛再改外觀':'',changed:()=>{carNext=0;void readCar();},closed:()=>{}});
const linkGuide=createLinkGuide(document,window,{panel:$('accountPanel'),json,post,tr});
const updates=createUpdateCenter(document,window,{panel:$('updatePanel'),json,post,tr,parked:stands,app:()=>/CarrotCockpit/.test(navigator.userAgent)});
async function openWraps(){const why=await wraps.show();if(why)remark(tr(why));}
$('linkLater').onclick=()=>{linkGuide.later();$('linkInvite').hidden=true;};$('linkOpen').onclick=()=>{linkGuide.later();$('linkInvite').hidden=true;open('account');};
const ownBody=createBody(document,window,{root:$('carBody'),notice:$('bodyNotice'),json,post,tr,speed:()=>{const v=state.get('carState')?.vEgo;return at_car()?v:null;},
  // Our own car from above, drawn once when the page is opened
  draw:canvas=>{const dpr=Math.min(devicePixelRatio||1,2),w=Math.round(canvas.clientWidth*dpr),h=Math.round(canvas.clientHeight*dpr);if(!w||!h)return false;
    if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h;}const ctx=canvas.getContext('2d');ctx.clearRect(0,0,w,h);
    return drawShowroom(ctx,{view:[0,Math.cos(1.5),Math.sin(1.5)],zoom:1.12},ownSkin(),{});}});
const at_car=()=>now()-state.stamp('carState')<1500;
function openTab(next){
  tab=next;
  for(const b of document.querySelectorAll('#settingsTabs button'))b.setAttribute('aria-selected',String(b.dataset.tab===next));
  for(const p of pages)p.hidden=p.dataset.page!==next;
  $('sheet').dataset.sheetFull=String(next==='all');
  if(next==='device'){deviceFrames.start('device');void loadDevice();}else deviceFrames.stop();
  if(next==='car')void loadCar();
  if(next==='cab'){showChoices();void drivers.refresh();void loadQuality();}
  if(next==='all')openAllSettings();else closeAllSettings();
}
for(const b of document.querySelectorAll('#settingsTabs button'))b.onclick=()=>b.dataset.tab==='all'&&appSettings?openSettings():openTab(b.dataset.tab);
async function loadDevice(){
  void drivingStyle.read();
  try{
    const [params,web]=await Promise.all([json('/api/params_bulk?names=DrivingSceneView,DeviceSceneLight,DeviceType,'+paramRows.map(r=>r.dataset.param).join()),json('/api/web_settings')]);
    webSettings=web.settings||{};showView(Number(params.values.DrivingSceneView));showLight(Number(params.values.DeviceSceneLight));showParams(params.values);showSignals();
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
  const value=Number(b.dataset.view),undo=guess(document.querySelectorAll('#deviceView button'),x=>x===b);write($('deviceStatus'),'正在切換…');
  try{
    await post('/api/param_set',{name:'DrivingSceneView',value,source:'cockpit'});
    const saved=Number((await json('/api/params_bulk?names=DrivingSceneView')).values.DrivingSceneView);
    if(saved!==value)throw Error();
    showView(saved);write($('deviceStatus'),'已設定，車機幾秒內更新');
  }catch{undo();write($('deviceStatus'),'車機沒有確認，請重試');}
};
let laneKey='';
/** How many lanes go our way, ours in blue when the map and the camera agree on it. */
function showLanes(sign){
  const box=$('laneCount');box.hidden=!sign;if(!sign)return;
  const key=[sign.own,sign.count,sign.held].join('|');if(key===laneKey)return;laneKey=key;
  box.replaceChildren(...Array.from({length:sign.count},(_,i)=>{const n=document.createElement('i');n.dataset.own=String(i+1===sign.own);n.dataset.held=String(i+1===sign.held);return n;}));
  box.setAttribute('aria-label',`${sign.own||'—'} / ${sign.count}`);
}
let turnLanesKey='';
/** The lanes of our exit in the card of the turn. Only where the map knows them. */
function showTurnLanes(sign){
  const box=$('turnLanes'),words=laneWords(sign);box.hidden=!words;if(!words)return;
  const key=[sign.lanes,sign.side,words.lang,tr(words)].join('|');if(key===turnLanesKey)return;turnLanesKey=key;
  box.innerHTML=[...sign.lanes].map(out=>`<i data-take="${out==='1'}"><svg viewBox="0 0 24 24"><path d="${out==='1'?sign.side==='left'?'M16 22v-8L7 5M15 4L6 4l0 9':'M8 22v-8l9-9M9 4l9 0 0 9':'M12 22V3M6 9l6-6 6 6'}"/></svg></i>`).join('')+'<em></em>';
  box.lastChild.textContent=tr(words);
}
let hintKey='';
/** What the map tells about the road ahead, one thing at a time. */
function showHint(hint,km){
  $('roadAhead').hidden=!hint;if(!hint)return;
  const step=hint.distance>=300?50:10,far=distanceText(hint.distance>=975?hint.distance:Math.max(step,Math.round(hint.distance/step)*step),km);
  const text=(HINT_WORDS[hint.kind]?tr(HINT_WORDS[hint.kind]).trimEnd()+' ':hint.name?hint.name+'　':hint.limit?Math.round(speedIn(hint.limit,km))+'　':'')+far,key=[hint.kind,text,hint.lanes].join('|');
  if(key===hintKey)return;hintKey=key;
  const box=$('roadAhead'),lanes=$('exitLanes');box.dataset.kind=hint.kind;box.querySelector('path').setAttribute('d',HINT_ICONS[hint.kind]);box.querySelector('span').textContent=text;
  lanes.hidden=!hint.lanes;lanes.innerHTML=[...hint.lanes].map(out=>`<svg viewBox="0 0 24 24" data-out="${out}"><path d="${{0:'M12 22V3M6 9l6-6 6 6',1:'M8 22v-8l9-9M9 4l9 0 0 9',2:'M16 22v-8L7 5M15 4L6 4l0 9'}[out]}"/></svg>`).join('');
}
function showSignals(){for(const b of document.querySelectorAll('#mapSignals button'))b.setAttribute('aria-pressed',String(webSettings['vision_map_'+b.dataset.fact]!==false));}
for(const b of document.querySelectorAll('#mapSignals button'))b.onclick=async()=>{
  const key='vision_map_'+b.dataset.fact,on=webSettings[key]===false;webSettings={...webSettings,[key]:on};showSignals();
  try{webSettings=(await post('/api/web_settings',{[key]:on})).settings||{};showSignals();lightsNext=0;write($('signalsStatus'),'已設定，車機幾秒內更新');}
  catch{webSettings={...webSettings,[key]:!on};showSignals();write($('signalsStatus'),'車機沒有確認，請重試');}
};
// Traffic lights around the car for the map. They come with the software of the device.
let lightsNext=0;
async function readLights(at){
  if(at<lightsNext||panel!=='map')return;lightsNext=at+15000;
  try{const marks=await json('/api/navigation/scene/signals');map.setSignals(marks.signals);map.setPlaces(marks.places);map.setLanes(marks.lanes);if(!marks.lanes?.length)lightsNext=at+4000;}catch{}
}
function showParams(values){for(const row of paramRows)for(const b of row.children)b.setAttribute('aria-pressed',String(Number(values?.[row.dataset.param])===Number(b.dataset.number)));}
for(const row of paramRows)for(const b of row.children)b.onclick=async()=>{
  const name=row.dataset.param,value=Number(b.dataset.number),note=row.nextElementSibling,undo=guess(row.children,x=>x===b);
  try{
    await post('/api/param_set',{name,value,source:'cockpit'});
    const saved=(await json('/api/params_bulk?names='+name)).values;
    if(Number(saved[name])!==value)throw Error();
    for(const other of row.children)other.setAttribute('aria-pressed',String(other===b));write(note,'車機已儲存');
  }catch{undo();write(note,'車機沒有確認，請重試');}
};
function showLight(value){for(const b of document.querySelectorAll('#deviceLight button'))b.setAttribute('aria-pressed',String(Number(b.dataset.light)===value));}
for(const b of document.querySelectorAll('#deviceLight button'))b.onclick=async()=>{
  const value=Number(b.dataset.light),undo=guess(document.querySelectorAll('#deviceLight button'),x=>x===b);write($('lightStatus'),'正在切換…');
  try{
    await post('/api/param_set',{name:'DeviceSceneLight',value,source:'cockpit'});
    const saved=Number((await json('/api/params_bulk?names=DeviceSceneLight')).values.DeviceSceneLight);
    if(saved!==value)throw Error();
    showLight(saved);write($('lightStatus'),'已設定，車機幾秒內更新');
  }catch{undo();write($('lightStatus'),'車機沒有確認，請重試');}
};
const groups=[];
function choice(id,key,changed){
  const group=$(id),show=()=>{for(const b of group.querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.dataset.value===String(prefs.get(key))));};
  for(const b of group.querySelectorAll('button'))b.onclick=()=>{prefs.set(key,b.dataset.value);showChoices();changed?.();};
  groups.push(show);
}
for(const [id,key] of [['appearance','appearance'],['alerts','alerts'],['autoLive','autolive'],['cornerMap','corner'],['blind','blind'],['arrows','arrows'],['pathColor','path'],['units','units'],['tyreUnit','tyre'],['startView','start'],['welcomeLive','autolive']])choice(id,key);
for(const [id,key] of [['textSize','text'],['edge','edge'],['accent','accent'],['speedSide','side'],['speedSize','speed']])choice(id,key,applyLayout);
choice('language','lang',applyChoices);choice('parktalk','parktalk',()=>{if(prefs.get('parktalk')!=='on')voice.stop();});choice('voice','voice',()=>{if(prefs.get('voice')==='on')sayExample();else voice.stop();});
function sayExample(){if(!voice.speak({'zh-tw':'導航語音已開啟',zh:'导航语音已开启',en:'Spoken turns are on',ko:'음성 안내를 켰습니다'}[words.lang],words.lang))write($('voiceNote'),'這個 App 或瀏覽器沒有語音功能');}
$('voiceTest').onclick=sayExample;
const toggle=(text,on,run,name)=>{const b=document.createElement('button');b.type='button';b.textContent=text;b.setAttribute('aria-pressed',String(on));if(name)b.dataset.value=name;b.onclick=run;return b;};
const DOCK_NAMES={map:'地圖',scene:'駕駛視覺',camera:'實況',music:'音樂',trips:'行程',car:'車況',signal:'方向燈'};
function showChoices(){
  for(const show of groups)show();
  showSwitches();
  for(const id of ['preset','welcomePreset'])for(const b of $(id).querySelectorAll('button')){b.setAttribute('aria-pressed',String(b.dataset.value===prefs.shape));b.onclick=()=>{prefs.preset(b.dataset.value);applyChoices();};}
  const cards=prefs.get('cards'),dock=prefs.get('dock');
  $('cardChoice').replaceChildren(...CARDS.map(id=>toggle(tr(CARD_NAMES[id]),cards.includes(id),()=>{prefs.set('cards',cards.includes(id)?cards.filter(x=>x!==id):[...cards,id]);applyChoices();},id)));
  const live=prefs.get('live');
  $('liveChoice').replaceChildren(...CARDS.map(id=>toggle(tr(CARD_NAMES[id]),live.includes(id),()=>{prefs.set('live',live.includes(id)?live.filter(x=>x!==id):[...live,id]);showChoices();},id)));
  $('dockChoice').replaceChildren(...DOCK.filter(id=>id!=='settings').map(id=>{
    const at=dock.indexOf(id),b=toggle((at<0?'':(at+1)+'　')+tr(DOCK_NAMES[id]),at>=0,()=>{const rest=dock.filter(x=>x!=='settings');prefs.set('dock',at>=0?rest.filter(x=>x!==id):[...rest,id]);applyChoices();},id);
    b.disabled=at<0&&dock.length>=MAX_DOCK;return b;}));
  $('dockNote').hidden=!dock.includes('signal');
  showDrivers();
}
const showSwitches=addSwitches(document,$('sheet')),cabPage=document.querySelector('[data-page=cab]');
const SHOWN={device:()=>{open('settings');openTab('device');},cab:()=>{open('settings');openTab('cab');},car:()=>open('car'),vehicles:()=>open('vehicles'),wrap:()=>void openWraps(),account:()=>open('account'),update:()=>open('update'),
  edit:()=>$('editCards').click(),classic:()=>$('classic').click()};
let driverForm='';
function showDrivers(){
  const host=$('drivers'),me=prefs.get('driver'),chosen=drivers.current;
  if(host.contains(document.activeElement)&&document.activeElement.tagName==='INPUT')return; // a name is being typed
  const row=document.createElement('div');row.className='cab-segments';
  row.append(toggle(tr('這台螢幕'),!chosen,()=>drivers.choose('')),...drivers.rows.map(d=>toggle(d.name,d.id===me,()=>drivers.choose(d.id))),toggle(tr('＋ 新增'),false,()=>{driverForm='add';showDrivers();}));
  const parts=[row];
  if(driverForm==='add'||driverForm==='rename'){
    const form=document.createElement('form'),input=document.createElement('input');form.className='cab-name';input.type='text';input.maxLength=24;input.value=driverForm==='rename'?chosen?.name||'':'';input.setAttribute('aria-label',tr('駕駛名稱'));input.placeholder=tr('駕駛名稱');
    const ok=document.createElement('button');ok.type='submit';ok.textContent=tr('儲存');
    const kind=driverForm,done=()=>{driverForm='';input.blur();showDrivers();};
    form.onsubmit=async event=>{event.preventDefault();const name=input.value.trim();if(!name)return;ok.disabled=true;input.blur();driverForm='';if(kind==='add')await drivers.add(name);else await drivers.rename(me,name);showDrivers();};
    const keys=document.createElement('span');keys.className='cab-keys';keys.append(ok,toggle(tr('取消'),false,done));form.append(input,keys);parts.push(form);
    setTimeout(()=>input.focus(),0);
  }else if(chosen){
    const keys=document.createElement('div');keys.className='cab-segments cab-quiet';
    keys.append(toggle(tr('改名'),false,()=>{driverForm='rename';showDrivers();}),toggle(tr(driverForm==='remove'?'確定刪除':'刪除'),false,()=>{if(driverForm!=='remove'){driverForm='remove';showDrivers();return;}driverForm='';void drivers.remove(me);}));parts.push(keys);
  }
  if(drivers.problem){const p=document.createElement('p');p.textContent=tr(drivers.problem);parts.push(p);}
  host.replaceChildren(...parts);
}
/** After any change of the layout: the words, the buttons in their order and the sizes. */
function applyChoices(){
  words.use(pickLanguage(prefs.get('lang'),navigator.languages||[navigator.language]));
  const dock=prefs.get('dock');
  for(const id of DOCK){const b=document.querySelector(`#dock [data-open=${id}]`);b.hidden=!dock.includes(id);}
  $('dock').append(...dock.map(id=>document.querySelector(`#dock [data-open=${id}]`)));
  applyLayout();write($('sheetTitle'),SHEETS[panel]||'');showMap();
  if(panel==='settings'||panel==='welcome')showChoices();
}
// ---- the cards on the map
const box=node=>{const r=node.getBoundingClientRect();return {x:r.left,y:r.top,w:r.width,h:r.height};};
const cards=createCards(document,window,{host:$('cards'),prefs,tr,placing,room(){
  const x=layout.insetX+18*layout.unit,y=layout.insetY+16*layout.unit,bounds={x,y,w:innerWidth-2*x,h:innerHeight-2*y},u=layout.unit;
  const taken=['drive','dock','turn','vehicle','link','mapTools','tripBar','signalBar','mapHelp','quickPlaces',...(panel==='camera'?['mapPane','cameraChoice']:[])].map($).filter(n=>!n.hidden&&n.offsetParent!==null||n.id==='mapPane'&&!n.hidden).map(box).filter(b=>b.w&&b.h);
  // Our own car and the way ahead of it stay free
  if(panel!=='camera'){const wide=layout.mode==='wide',cx=innerWidth*(panel==='scene'?.5:layout.carX),cy=innerHeight*(wide?panel==='map'?.7:.66:.62);taken.push({x:cx-95*u,y:cy-190*u,w:190*u,h:270*u});if(panel==='map')taken.push({x:cx-60*u,y:cy-420*u,w:120*u,h:420*u});}
  else taken.push({x:innerWidth*.3,y:innerHeight*.28,w:innerWidth*.4,h:innerHeight*.45}); // the vehicle ahead
  // Places are chosen on the map. On the live picture the cards line up by themselves
  return {bounds,taken,mode:panel==='camera'?'live':layout.mode,corner:prefs.get('side')==='right'?'left':'right'};
}});
function endEditing(){if(cards.editing)edit(false);}
function edit(on){cards.edit(on);$('editBar').hidden=!on;body.dataset.editing=String(on);}
$('editCards').onclick=()=>{open('map');edit(true);};
$('editLive').onclick=()=>{bareWhenLive=false;open('camera');bare(false);edit(true);};
$('editDone').onclick=()=>edit(false);
$('editReset').onclick=()=>{if(panel!=='camera'){prefs.set('places',{});prefs.set('sizes',{});return;}const {live,...rest}=prefs.get('places');prefs.set('places',rest);};
$('welcomeDone').onclick=()=>open('map');
let gpu=null,gpuAt=-Infinity,gpuNext=0;
async function readGpu(at){
  if(at<gpuNext)return;gpuNext=at+4000;
  try{const v=await json('/api/cab/gpu');if(v.gpu){gpu=v.gpu;gpuAt=now();}}catch{}
}
/** The road we are on: what the navigation says, otherwise the name on the map beside us. */
let road='',roadAt=-Infinity;
function roadName(at){
  const told=String(state.get('carrotMan')?.szPosRoadName||'').trim(),name=(at-state.stamp('carrotMan')<3000?told:'')||map.road;
  if(name){road=name;roadAt=at;}
  return at-roadAt<15000?road:'';
}
const waitForInfo=async at=>{infoAt=at;try{info=await json('/api/vehicle/info');}catch{if(at-infoFresh>60000)info=null;return;}infoFresh=at;};
let infoFresh=-Infinity;
// The device encodes one stream for all screens. It takes over the size when nobody is watching.
function showQuality(value){const shown=value==='540'?'standard':value;for(const b of document.querySelectorAll('#streamQuality button'))b.setAttribute('aria-pressed',String(b.dataset.value===shown));}
async function loadQuality(){
  try{
    const [web,params]=await Promise.all([json('/api/web_settings'),json('/api/params_bulk?names=CarrotVisionViewers')]);
    webSettings=web.settings||{};showQuality(webSettings.vision_stream_resolution);showViewers(params.values.CarrotVisionViewers);
  }catch{write($('streamNote'),'無法讀取，請確認車機連線');}
}
function showViewers(value){const n=String(Math.max(1,Math.min(3,Number(value)||1)));for(const b of document.querySelectorAll('#viewers button'))b.setAttribute('aria-pressed',String(b.dataset.value===n));}
for(const b of document.querySelectorAll('#viewers button'))b.onclick=async()=>{
  const undo=guess(document.querySelectorAll('#viewers button'),x=>x===b);
  try{
    await post('/api/param_set',{name:'CarrotVisionViewers',value:Number(b.dataset.value),source:'cockpit'});
    const saved=(await json('/api/params_bulk?names=CarrotVisionViewers')).values.CarrotVisionViewers;
    if(String(saved)!==b.dataset.value)throw Error();
    showViewers(saved);
  }catch{undo();write($('viewersNote'),'車機沒有確認，請重試');}
};
for(const b of document.querySelectorAll('#streamQuality button'))b.onclick=async()=>{
  const undo=guess(document.querySelectorAll('#streamQuality button'),x=>x===b);write($('streamNote'),'正在設定…');
  try{
    webSettings=(await post('/api/web_settings',{vision_stream_resolution:b.dataset.value})).settings||{};
    if(webSettings.vision_stream_resolution!==b.dataset.value)throw Error();
    showQuality(b.dataset.value);write($('streamNote'),'已設定，下次開啟實況時套用');
  }catch{undo();write($('streamNote'),'車機沒有確認，請重試');}
};
$('classic').onclick=()=>{location.href='/cockpit?classic=1';};
$('parkingRecord').onclick=()=>{location.href='/parking-record.html';};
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
  const facts=$('carFacts'),rows=[],far=(km,digits=0)=>speedIn(km,metric()).toFixed(digits)+(metric()?' 公里':' 英里');
  try{
    const v=await json('/api/vehicle/info');
    if(Number.isFinite(v.level))rows.push([v.powertrain==='electric'?'電量':'油量',Math.round(v.level)+' %'+(v.level_at_start?'（發動時）':'')]);
    rows.push(['小電瓶',number(v.voltage,'V',1)]);
    if(v.distance?.last?.driven)rows.push([v.distance.driving?'本次行程':'上次行程',far(v.distance.last.driven,1)],['其中輔助駕駛',far(v.distance.last.assisted,1)]);
    if(v.distance?.total)rows.push(['輔助駕駛累計',far(v.distance.total.assisted)]);
    const start=startFacts(v.at_start,metric());rows.push(...start.rows);
    write($('carNote'),start.weak?'小電瓶電量偏低，外接顯示卡可能因電壓不足停用':start.rows.length?'電量、胎溫和里程是上次發動時的數值':'');
  }catch{write($('carNote'),'暫時讀不到車況');}
  const [fl,fr,rl,rr]=['fl','fr','rl','rr'].map(k=>tyre(state.get('carState')?.tpms?.[k],prefs.get('tyre'))?.text||'—'),unit=' '+tyreUnit(prefs.get('tyre'));
  if([fl,fr,rl,rr].some(x=>x!=='—'))rows.push(['胎壓 前',fl+'  '+fr+unit],['胎壓 後',rl+'  '+rr+unit]);
  facts.replaceChildren(...rows.map(([name,value])=>{const d=document.createElement('div'),s=document.createElement('small'),b=document.createElement('b');s.textContent=tr(name);b.textContent=tr(value);d.append(s,b);return d;}));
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
  const asked=destination,late=new AbortController(),timer=setTimeout(()=>late.abort(),5000);
  let answer=null;
  try{
    const value=await json('/api/navigation/route_view',{signal:late.signal});
    position=value.position||null;answer={coordinates:routeCoordinates(value),instruction:value.instruction||null,id:value.route_id||0};
  }catch{}
  try{
    // Ended meanwhile: the answer still has the old route
    if(asked&&!destination)return;
    route=keepRoute(route,answer,now(),!!destination);
    map.setRoute(route.coordinates,route.coordinates.length?String(route.id):'');
  }finally{clearTimeout(timer);routeBusy=false;routeNext=now()+(route.coordinates.length?1000:destination?500:3000);}
}
async function refreshDestination(){try{const v=await json('/api/navigation/destination');destination=v.destination;routeState=v.route_state||'idle';}catch{}}
const ROUTE_STATES={ready:'導航中：',no_route:'找不到路線：',no_data:'請先下載導航資料：',external:'其他導航使用中，暫停：'};

// ---- gestures on the map
{
  const points=new Map();let span=0;
  const c=map.canvas;
  c.addEventListener('pointerdown',e=>{points.set(e.pointerId,[e.clientX,e.clientY]);c.setPointerCapture?.(e.pointerId);span=0;});
  c.addEventListener('pointermove',e=>{
    const p=points.get(e.pointerId);if(!p||panel==='camera'||cards.editing)return;
    const next=[e.clientX,e.clientY];
    if(points.size===1)map.turnBy((next[0]-p[0])/innerWidth*2.4,now());
    points.set(e.pointerId,next);
    if(points.size===2){const [a,b]=[...points.values()],d=Math.hypot(a[0]-b[0],a[1]-b[1]);if(span)map.zoomBy(d/span);span=d;}
  });
  const up=e=>{points.delete(e.pointerId);span=0;};c.addEventListener('pointerup',up);c.addEventListener('pointercancel',up);
  c.addEventListener('wheel',e=>{map.zoomBy(e.deltaY<0?1.12:1/1.12);e.preventDefault();},{passive:false});
}
// ---- gestures on the 3D view
{
  const pane=$('scenePane');
  pane.addEventListener('pointerdown',e=>{viewTurn.down(e.pointerId,e.clientX,e.clientY);pane.setPointerCapture?.(e.pointerId);});
  pane.addEventListener('pointermove',e=>{const box=pane.getBoundingClientRect();viewTurn.move(e.pointerId,e.clientX,e.clientY,box.width,box.height);});
  const up=e=>viewTurn.up(e.pointerId);pane.addEventListener('pointerup',up);pane.addEventListener('pointercancel',up);
  pane.addEventListener('wheel',e=>{viewTurn.zoomBy(e.deltaY<0?1.12:1/1.12);e.preventDefault();},{passive:false});
}
$('zoomIn').onclick=()=>map.zoomBy(1.35);$('zoomOut').onclick=()=>map.zoomBy(1/1.35);$('recentre').onclick=()=>map.recentre();

// ---- ten times a second: numbers and texts
let iconShown='';
const LAMP_NAMES={red:'紅燈',yellow:'黃燈',green:'綠燈'};
function icon(kind){if(kind===iconShown)return;iconShown=kind;$('turnIcon').innerHTML=`<path d="${ICONS[kind]||ICONS.straight}"/>`;}
const parkSteer=createParkSteerTest($('parkSteer'),{json,post,tr});const parkHold=createParkHoldTest($('parkHold'),{json,post,tr});
const parkingVoice=createParkingVoice({tr,speaking:()=>voice.speaking,speak:text=>{if(prefs.get('parktalk')==='on')voice.speak(text,words.lang);}});
const parkingGuide=createParkingGuide($('parkingGuide'),{tr,toast,voice:parkingVoice,now,send:(action,space)=>post('/api/parking/guide',space===undefined?{action}:{action,space})});
function showGuide(at){
  const car=state.get('carState'),valid=car?.canValid&&!car.canTimeout&&at-state.stamp('carState')<500;
  if(panel!=='scene'||!scene){parkingGuide.close();delete body.dataset.steps;return;}
  body.dataset.steps=String(parkingGuide.update(intentFeed.guide(),valid?car:null,metric(),{lang:words.lang,quiet:(alert?.level||0)>=2}));
}
function slow(at){
  const t=telemetry(state),speeds=compactInstruments(state,at),car=state.get('carState');
  intentFeed.update(!document.hidden);intent=intentFeed.read();showGuide(at);parkSteer.show(panel==='settings'&&tab==='device'&&!document.hidden);parkHold.show(panel==='settings'&&tab==='device'&&!document.hidden);
  ownBody.show(panel==='settings'&&tab==='car'&&!document.hidden);ownBody.tick({visible:!document.hidden,quiet:(alert?.level||0)>=2||cards.editing});
  void refreshRoute(at);
  const light=intent?.light,shade=dayNight(at,{choice:prefs.get('appearance'),light,hour:new Date().getHours()}),status=link.status(at);
  night=shade.night;
  if(body.classList.contains('night')!==night){body.classList.toggle('night',night);navigator2()?.setNight(night);try{allFrame?.contentDocument?.documentElement.classList.toggle('cockpit-night',night);}catch{}}
  write($('lightSource'),prefs.get('appearance')!=='device'?'固定配色':shade.known?'依車外亮度自動切換':'車機未提供亮度，暫依時間切換');
  const kph=intent?.speedKph??speeds.speedKph,km=metric(),speed=speedIn(kph,km),set=speedIn(intent?.cruiseKph??speeds.cruiseKph,km),facts=intentFeed.facts(),told=intent?.limitKph??t.limit,limit=speedIn(told??facts?.limit,km);
  write($('speedUnit'),km?'km/h':'mph');
  write($('speed'),Number.isFinite(speed)?String(Math.round(speed)):'—');
  $('speed').dataset.empty=String(!Number.isFinite(speed));
  if(panel==='camera'){
    const shown=liveCluster(kph,state.get('carControl'));
    $('speedArc').style.setProperty('--part',String(shown.part));$('drive').dataset.active=String(shown.active);write($('driveState'),shown.text);
  }
  write($('setLabel'),t.enabled?'設定 ':'未啟用');write($('setSpeed'),t.enabled&&Number.isFinite(set)?String(Math.round(set)):'—');
  document.querySelector('.cab-set').dataset.on=String(t.enabled===true);
  $('limit').hidden=!Number.isFinite(limit);$('limit').dataset.map=String(!Number.isFinite(told));if(Number.isFinite(limit))write($('limit'),String(Math.round(limit)));
  // One late answer does not blink it away
  if(intent)lastSign={kph:intent.signKph,at};
  const sign=lastSign&&at-lastSign.at<3000?lastSign.kph:null,signed=speedIn(sign,km);$('signLimit').hidden=!Number.isFinite(sign);if(Number.isFinite(sign))write($('signLimit').firstElementChild,String(Math.round(signed)));
  const lamp=intentFeed.signals().signalLamp,lit=Object.hasOwn(LAMP_NAMES,lamp);$('lamp').hidden=!lit;
  if(lit&&$('lamp').dataset.color!==lamp+words.lang){$('lamp').dataset.color=lamp+words.lang;$('lamp').dataset.lamp=lamp;$('lamp').setAttribute('aria-label',tr(LAMP_NAMES[lamp]));}
  const gear={park:'P',reverse:'R',neutral:'N'}[t.gear]||'';write($('gear'),gear);
  // Navigation
  const step=route.instruction;
  if(step){
    const kind=turnKind(step);icon(kind);write($('turnDistance'),distanceText(step.distance,km));write($('turnText'),[TURN_WORDS[kind],step.text].filter((t,i,all)=>t&&all.indexOf(t)===i).join('　'));
  }else{icon('search');write($('turnDistance'),'');write($('turnText'),destination?status.state==='ok'?(ROUTE_STATES[routeState]||'正在規劃路線：')+destination.place_name:'等待車機連線':'要去哪裡？');}
  const turnSign=nextSign(at);showTurnLanes(turnSign);
  const next=step?.then;$('then').hidden=!next;
  if(next){const k=turnKind(next);if($('then').dataset.kind!==k+words.lang){$('then').dataset.kind=k+words.lang;$('then').innerHTML=`<span></span><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[k]||ICONS.straight}"/></svg><span></span>`;$('then').firstChild.textContent=tr('接著');$('then').lastChild.textContent=tr(TURN_WORDS[k]);}}
  {const exit=panel==='map'?roadHint(intentFeed.facts()?.hint):null,far=exit?.kind==='exit'&&exit.name&&exit.name!==turnSign?.name?distanceText(exit.distance,km):'';$('nextExit').hidden=!far;if(far)write($('nextExit'),tr('下個出口')+'　'+exit.name+'　'+tr(far));}
  $('turn').dataset.exit=String(step?.type==='off ramp');$('turn').dataset.idle=String(!step);body.dataset.guiding=String(!!step);
  const trip=tripSummary(step,new Date(),km);
  // The entries come back for some seconds, and stay on the other views
  const beside=panel==='search'&&navView==='along',bar=!!trip&&(beside||['map','camera'].includes(panel))&&!cards.editing&&(panel!=='map'||at>menuUntil);
  $('tripAlong').setAttribute('aria-current',String(beside));
  $('tripBar').hidden=!bar;body.dataset.trip=String(bar);placeSignalBar(bar&&panel==='map');map.setOwnLane(readSurroundings(intent?.surroundings)?.lane,at);map.setTurn(step&&!['straight','end'].includes(turnKind(step))?Math.max(0,step.distance-(at-route.at)/1000*(car?.vEgo||0)):null);
  const quick=!destination&&!step&&panel==='map'&&!cards.editing;$('quickPlaces').hidden=!quick;if(quick)void readSpots(at);
  if(bar){write($('tripArrival'),trip.arrival);write($('tripTime'),trip.time);$('tripWay').textContent=tr('剩餘 ')+tr(trip.distance);$('tripVoice').setAttribute('aria-pressed',String(prefs.get('voice')==='on'));}
  if(panel==='search')navigator2()?.setMoving(driving());
  if(at-infoAt>15000)void waitForInfo(at);
  if(cards.editing&&car?.vEgo>.3)endEditing();
  followMusic(at);void readLights(at);
  showLanes(panel==='scene'&&!swing?laneSign(readSurroundings(intent?.surroundings)):null);
  {const ahead=panel==='scene'&&!swing?roadHint(facts?.hint):null,hint=ahead?.kind==='exit'&&turnSign?.exit&&prefs.get('arrows')==='on'&&turnSign.name===ahead.name?null:ahead;showHint(hint,km); // our own exit has its plate

   const lights=intentFeed.signals(),far=panel==='scene'&&!swing&&!hint?lights.signalDistance:null,post=lights.signalHeads.find(r=>Number.isFinite(r[0])&&Math.abs(r[0]-far)<3);
   $('signalAhead').dataset.lamp=far!==null&&post?post[4]:'unknown';$('signalAhead').hidden=far===null;if(far!==null)$('signalAhead').lastElementChild.textContent=distanceText(Math.max(5,Math.round(far/(far>=20?10:5))*(far>=20?10:5)),km);}
  if(panel==='camera'?prefs.get('live').includes('gputemp'):prefs.get('cards').includes('gputemp'))void readGpu(at);
  cards.render({info,car,trip:bar&&!cards.editing?null:trip,metric:km,tyreUnit:prefs.get('tyre'),now:new Date(),device:state.get('deviceState'),gpu:at-gpuAt<20000?gpu:null,link:link.quality(at),road:roadName(at),music:nowPlaying?.music},cards.editing||['map','scene','camera'].includes(panel)&&body.dataset.bare!=='true'&&!(swing&&layout.mode==='tall'),panel,panel==='camera'?prefs.get('live'):null);
  // Beside us
  const sides=sideView(car,prefs.get('blind')==='on');
  for(const [id,side] of [['sideLeft',sides.left],['sideRight',sides.right]]){const n=$(id),show=side.lamp||side.near;n.hidden=!show;if(show){n.dataset.lamp=String(side.lamp);n.dataset.near=String(side.near);}}
  $('editCards').disabled=$('editLive').disabled=car?.vEgo>.3;write($('editNote'),car?.vEgo>.3?'停妥後可以編輯':'在地圖上拖曳卡片，點一下換大小');
  signalKeys.tick(at);signalArrows.tick(at,(panel==='map'||panel==='scene')&&!cards.editing);styleCard.tick(at,panel==='scene'&&!cards.editing);
  // A new screen is asked once how it should look, but never while the car moves
  if(prefs.get('welcomed')==='no'&&panel==='map'&&(car?car.vEgo<.1:state.get('deviceState')?.started===false)){prefs.set('welcomed','yes');open('welcome');showChoices();}
  const parked=parkedNow(car,state.get('deviceState'));body.dataset.parked=String(parked);
  $('appUpdate').hidden=!(panel==='map'&&!cards.editing&&appUpdate.due(parked));
  $('linkInvite').hidden=!(panel==='map'&&!cards.editing&&$('appUpdate').hidden&&prefs.get('welcomed')!=='no'&&linkGuide.due(parked));
  wraps.tick();linkGuide.tick(at);if(panel==='update')void updates.tick(at,status.state!=='lost');
  // Warnings of the device come first, then why the car slows down or waits
  alert=deviceAlert(state.get('selfdriveState'));
  const shown=prefs.get('alerts')==='on'?alert:null,full=shown?.level===3;
  $('alert').hidden=!full;if(full){write($('alert').firstElementChild,shown.title);write($('alert').lastElementChild,shown.detail);}
  // The picture can stand still or show an old warning while the link is down
  const cut=status.state==='lost'&&['camera','scene'].includes(panel)?{level:2,title:'車機連線中斷',detail:'畫面可能已停住，請看車機螢幕與路況'}:null;
  const text=cut||(shown&&!full)?cut||shown:sides.text?{level:2,title:sides.text,detail:''}:intent?.lane?{level:intent.laneAct?'act':2,title:intent.lane,detail:intent.laneDetail||'',wait:intent.laneWait}:SLOWING.test(intent?.reason||'')?{level:1,title:intent.reason,detail:''}:intent?.suggestion?.words?{level:'tip',title:intent.suggestion.words[0],detail:intent.suggestion.words[1]}:null;
  $('message').hidden=!text||full;
  // Never beside a warning, and not over a page that somebody uses
  body.dataset.asking=String(takeoverAsk.update(readAsk(intent?.takeover),(alert?.level||0)<2&&!cut&&$('sheet').hidden&&!cards.editing&&['map','scene','camera'].includes(panel)));
  if(text){
    const key=[text.title,text.detail,words.lang].join('|');
    if($('message').dataset.key!==key){$('message').dataset.key=key;$('message').replaceChildren(tr(text.title));if(text.detail){const s=document.createElement('small');s.textContent=tr(text.detail);$('message').append(s);}}
    $('message').dataset.level=String(text.level);showWait($('message'),text.wait);
  }
  if(prefs.get('voice')==='on'&&body.dataset.steps!=='true')voice.update(step,{speed:car?.vEgo,lang:words.lang,metric:km,route:route.id,quiet:(alert?.level||0)>=2});
  const at_stop=stopCalls.update({stops:destination?.stops,goal:destination?.place_name,active:!!step,position,lang:words.lang});if(at_stop&&prefs.get('voice')==='on'&&(alert?.level||0)<2)voice.speak(at_stop,words.lang);
  $('link').dataset.state=status.state;write($('linkText'),light?.tunnel?'隧道中':ROUGH[map.rough]?ROUGH[map.rough]:map.coasting?'GPS 訊號中斷':status.text);$('link').dataset.calm=String(status.state==='ok'&&!light?.tunnel&&!map.rough&&!map.coasting);
  if(autoLive(at,{on:prefs.get('autolive')==='on',started:state.get('deviceState')?.started,home:panel==='map'||panel===prefs.get('start')&&panel==='scene'})){open('camera');bareWhenLive=true;}
  trips.block(Number.isFinite(car?.vEgo)&&car.vEgo>.3);
  // P, D and tunnels have their animations in the 3D view
  const known=car?.canValid===true&&!car.canTimeout&&at-state.stamp('carState')<500;
  const page=cards.editing?null:visit({panel,car:!known?null:car.gearShifter==='park'?'park':car.gearShifter==='drive'?'drive':null,tunnel:light?.tunnel===true||!!light?.span,swinging:!!swing||body.dataset.steps==='true'});
  if(page&&page!==panel)open(page);
  $('powerOff').disabled=!(t.parked===true);
  $('recentre').dataset.moved=String(map.moved);
  const player=audio();
  if(player){volume=duckedVolume(volume,alert||(voice.speaking?{level:1}:null),.1);if(Math.abs(player.volume-volume)>.005)player.volume=volume;}
  skins.refresh?.();void readCar();
  if(at-destinationAt>8000){destinationAt=at;void refreshDestination();void vehicles.refresh();}
  else if(destination&&!route.coordinates.length&&at-stateAt>1000){stateAt=at;void refreshDestination();} // a route is being calculated
}
const appUpdate=createAppUpdate(window);
$('appLater').onclick=$('appOpen').onclick=()=>{appUpdate.later();$('appUpdate').hidden=true;};
let destinationAt=-Infinity,stateAt=-Infinity;
// How long a tap of the lever still waits for room, as a ring
function showWait(box,wait){
  let ring=box.querySelector('.cab-wait');
  if(!Array.isArray(wait)){ring?.remove();return;}
  if(!ring){ring=document.createElement('span');ring.className='cab-wait';box.append(ring);}
  ring.style.setProperty('--part',String(Math.round(Math.max(0,Math.min(1,wait[1]))*360))+'deg');const left=String(Math.max(1,Math.round(wait[0])));if(ring.dataset.left!==left)ring.dataset.left=left;
}
const SLOWING=/減速|煞|停|接近|切入|號誌|彎|限速|測速|路口/;

const steady=createSteadyTracks();
/** Our own way, to tell who moves over ground, who crosses it and whom we brake for. */
function moves(at){
  const car=state.get('carState');
  if(!car?.canValid||car.canTimeout||!(at-state.stamp('carState')<500)||!Number.isFinite(car.vEgo))return null;
  const speed=car.gearShifter==='reverse'?-car.vEgo:car.vEgo,lead=state.get('radarState')?.leadOne,path=state.get('modelV2')?.position;
  return {speed,turn:Number.isFinite(car.steeringAngleDeg)?speed*car.steeringAngleDeg*STEER_TO_CURVE:0,path:x=>pathLateral(path,x+1.52),
    cause:stripes?.on&&lead?.status&&at-state.stamp('radarState')<500?[lead.dRel,-lead.yRel]:null};
}
function traffic(at){
  const stamps={modelV2:state.stamp('modelV2'),radarState:state.stamp('radarState'),carState:state.stamp('carState')};
  return parkVehicles(steady(cockpitTraffic(state.get('modelV2'),state.get('radarState'),stamps,at,[],state.get('carState'),intent?.corners,intent?.sceneObjects??null,intentFeed.signals().signalHeads,intent?.headings,intent?.standingRadar),at,moves(at)),intentFeed.spaces());
}
let turnedAt=0,zonedAt=0,backedAt=0;
/** Where the driver has turned the view, or the view from above while the car waits. */
function sceneTurn(car,at,tunnel){
  const dt=Math.min(.2,Math.max(0,(at-turnedAt)/1000));turnedAt=at;
  if(swing||tunnel?.low>0)viewTurn.home();
  const turn=viewTurn.update(dt),valid=car?.canValid&&!car.canTimeout&&at-state.stamp('carState')<500?car:null;
  const above=overhead.update(valid,dt,{allowed:!turn.held&&!(tunnel?.low>0),reduced:calm?.matches===true});
  return {yaw:turn.yaw,pitch:turn.pitch,driveZoom:turn.zoom,above};
}
function frame(at){
  if(paused||document.hidden)return;
  requestAnimationFrame(frame);
  if(at-lastSlow>=100){lastSlow=at;slow(at);}
  if(touch.still&&at-lastFrame<400)return; // the key that was just pressed comes first
  // 30 pictures a second are enough for a map and leave room for the box's other work
  if(at-lastFrame<(panel==='scene'?swing&&!swing.done||overhead.moving||reverseView.moving||viewTurn.moving?15:48:panel==='camera'?98:31))return; // the corner map leaves the video its time
  lastFrame=at;
  {
    const car=state.get('carState'),valid=car?.canValid&&!car.canTimeout&&at-state.stamp('carState')<500?car:null,dt=Math.min(.2,Math.max(0,(at-movedAt)/1000));movedAt=at;
    stripes=brakeStripes(brakeDemand(valid,state.get('carControl'),state.get('longitudinalPlan'),state.get('selfdriveState')?.enabled===true),dt);slot=slotView.update(intent?.suggestion,dt);
  }
  const car=state.get('carState'),model=state.get('modelV2'),tunnel=tunnelMotion(intent?.light,car?.vEgo,at),tracks=traffic(at);zones=besideZones.update(prefs.get('blind')==='on'&&car?.canValid&&!car.canTimeout&&at-state.stamp('carState')<500?car:null,tracks,Math.min(.2,Math.max(0,(at-zonedAt)/1000)));zonedAt=at;
  const ratio=Math.min(devicePixelRatio||1,1.5);
  if(!$('mapPane').hidden){
    const box=$('mapPane').getBoundingClientRect(),u=layout.unit,wide=layout.mode==='wide',corner=panel==='camera',sheet=!$('sheet').hidden&&panel!=='search';
    const place=corner?{x:.5,y:.72}:{x:sheet&&wide?(panel==='music'?.36:.87):layout.carX,y:wide?.7:.62};
    const lead=state.get('radarState')?.leadOne;
    const own=ownSkin();
    const ready=map.render(at,{width:box.width,height:box.height,ratio,tracks,model,night,speed:car?.vEgo||0,car:{surface:drivingSurface(document,own.id),skin:own,lamps:vehicleLamps(car,!car,at,own.id),speed:car?.vEgo},lead:lead?.status&&lead.radar?'radar:'+lead.radarTrackId:null,brake:car?.brakeLights===true,place,
      keep:corner?{left:0,right:0,top:box.height,bottom:0}:{left:wide?330*u:10,right:120*u,top:wide?90*u:140*u,bottom:(wide?130:230)*u}});
    $('mapPane').dataset.ready=String(ready);
    const linked=link.status(at).state==='ok',remark=$('mapNotice').dataset.remark;
    const helping=mapHelp.update(at,{visible:panel==='map'&&linked&&!remark&&!cards.editing,reason:ready?'':map.reason,parked:parkedNow(car,state.get('deviceState'))});
    write($('mapNotice'),remark?remark:ready||helping||panel==='camera'?'':!linked?'等待車機連線':map.reason==='loading'?'正在載入地圖':'');
  }else{write($('mapNotice'),'');$('mapHelp').hidden=true;}
  if(scene&&panel==='scene'){
    const box=$('scenePane').getBoundingClientRect(),preview={model,radar:state.get('radarState'),tracks,signals:signalIndicators(intentFeed.signals()),spaces:intentFeed.spaces(),displayPath:scenePath(model),steering:state.get('carControl')?.latActive===true};
    // The buttons cover the lower edge: our own car and a vehicle behind have to be seen above them.
    const points=rear(tracks,at),skin=ownSkin(),around=readSurroundings(intent?.surroundings);
    const w=Math.round(box.width*ratio),h=Math.round(box.height*ratio);
    const view={bottomFraction:layout.mode==='tall'?.24:.17,roadOverview:true,...sceneTurn(car,at,tunnel),distance:10.5,...(points.length?{rearPoints:points}:{})};
    preview.tunnel=tunnel;preview.facts=swing?null:intentFeed.facts();preview.stripes=stripes;preview.laneCodes=steadyCodes(laneCodes(car,model,at),around?.marks);preview.around=swing?null:around;preview.roadPaint=swing?null:intentFeed.paint();preview.route=swing?null:routeOnRoad();preview.routeMoved=Math.max(0,car?.vEgo||0)*Math.max(0,at-roadRouteAt)/1000;preview.compactLanes=deviceType!=='tizi';preview.slot=slot;preview.zones=zones;
    const asked=parkingGuide.spaceOffered();if(asked!==null)preview.spaces=preview.spaces.map(s=>s.id===asked?{...s,state:'nearest'}:s.state==='nearest'?{...s,state:'free'}:s);
    // Backing up: more room behind our car, seen from higher up, with the ground the cameras saw before
    const backing=reverseView.update(car?.canValid&&!car.canTimeout&&at-state.stamp('carState')<500?car:null,Math.min(.2,Math.max(0,(at-backedAt)/1000)),{reduced:calm?.matches===true});backedAt=at;
    const sensed=backing>0?intentFeed.zones():null,nearest=sensorWords(sensed);
    if(backing>0){
      const {seen,steering}=intentFeed.reversing();
      view.pitch+=8*backing;view.distance-=3.5*backing;view.rearPoints=[...points,{x:-5*backing,y:0,rearRadar:true}];preview.spaces=plainSpaces(preview.spaces);
      preview.reverse={level:backing,seen,zones:sensed,way:car?.gearShifter==='reverse'?reverseWay(car.steeringAngleDeg,steering,skin.scale?.[0]||1):[]};
      if(backing>.5)Object.assign(preview,{model:null,displayPath:null,facts:null,slot:null,route:null,roadPaint:null}); // the way ahead does not matter now
    }
    preview.near=nearFade.update(backing>0||swing?null:intentFeed.near(),Math.min(.2,Math.max(0,(at-nearAt)/1000)));nearAt=at;
    $('reverseNote').hidden=!(backing>.5);$('scenePane').dataset.backing=String(backing>.5);
    $('reverseNear').hidden=!nearest;if(nearest){write($('reverseNear'),nearest.where.map(tr).join(' · ')+'  '+tr(nearest.away));$('reverseNear').dataset.level=nearest.level;}
    // The first pictures take longer, the way of the view starts after them
    swing=sceneFrames<SCENE_READY||reverseView.shown?null:swingView(car,at);
    if(swing){
      if(!swingFrom||swing.returning)swingFrom=sceneCamera(w,h,{...view,skinScale:skin.scale});
      Object.assign(view,{parkStart:swingFrom,parkOrbit:swing.orbit,parkZoom:layout.mode==='wide'?1.3:1.1});preview.parkFade=swing.fade;
      if(swing.fade===1)Object.assign(preview,{model:null,radar:null,tracks:[],signals:[],spaces:[],displayPath:null,tunnel:null});
    }else swingFrom=null;
    $('scenePane').dataset.parked=String(!!swing);
    scene.render(w,h,preview,{night,rainbow:intentFeed.rainbow(),skin,lamps:vehicleLamps(car,!car,at,skin.id),view});
    if(sceneFrames<SCENE_READY&&++sceneFrames===SCENE_READY){$('scenePane').dataset.ready='true';showMap();}
  }
}

const LIVE_AWAY=60000;let liveLeaving=null; // ms that the live picture waits behind the car's own cameras, starting it takes seconds
function resume(){if(!paused&&lastFrame)return;paused=false;clearTimeout(liveLeaving);liveLeaving=null;link.resume();routeNext=0;if(panel==='camera')selectCamera(camera);if(panel==='settings'&&tab==='device')deviceFrames.start('device');lastFrame=1;requestAnimationFrame(frame);}
function pause(leaving=false){
  paused=true;link.pause(leaving===true);voice.stop();intentFeed.clear();cameraFrames.stop();deviceFrames.stop();
  if(leaving===true){clearTimeout(liveLeaving);liveLeaving=null;live.stop();}
  else liveLeaving??=setTimeout(()=>{liveLeaving=null;if(paused)live.stop();},LIVE_AWAY);
}
document.addEventListener('visibilitychange',()=>{if(document.hidden)pause();else{paused=true;resume();}});
addEventListener('pagehide',event=>{pause(true);if(!event.persisted){closeScene();map.dispose();media?.dispose();}});
addEventListener('pageshow',event=>{if(event.persisted){paused=true;resume();}});
// What the Android app expects of this page
// Speaking instead of typing: the app listens, the words go to the search
function listen(){
  if(!appListens(navigator.userAgent))return false;
  askApp(listenLink(words.lang));return true;
}
/** A short note that is seen on every page. */
function remark(text){const n=panel==='search'&&navigator2();if(n?.note)n.note(text);else if(panel==='camera')toast(text);else{$('mapNotice').dataset.remark=text;setTimeout(()=>{if($('mapNotice').dataset.remark===text)delete $('mapNotice').dataset.remark;},5000);}}
window.CarrotCockpit={layoutVersion:24,pause,resume(){paused=true;resume();},listen,
  heard(text){
    const said=String(text||'').trim().slice(0,100);
    if(!said){remark(tr('沒有聽清楚，請再說一次'));return false;}
    if(panel!=='search')navigate('pick');
    const tell=(left)=>{const n=navigator2();if(n?.find)n.find(said);else if(left>0)setTimeout(()=>tell(left-1),200);};
    tell(40);return true;
  },
  music(value){nowPlaying?.set(value);},
  unheard(why){write($('voiceNote'),why==='voice'?'這台裝置沒有這個語言的語音，請到系統設定安裝':'這台裝置沒有語音辨識服務');remark(tr(why==='voice'?'這台裝置沒有這個語言的語音，請到系統設定安裝':'這台裝置沒有語音辨識服務'));},
back(){
  if(wraps.open){wraps.shut();return true;}
  if(panel==='search'){if(navigator2()?.back())return true;open(guideFrom);return true;}
  if(body.dataset.bare==='true'){bare(false);return true;}
  if(cards.editing){edit(false);return true;}
  if(panel!=='map'){open('map');return true;}
  return false;
},
  // For the settings screens of the app
  choices(){showChoices();void loadQuality();return readChoices(cabPage,tr);},choose:(id,value)=>pressChoice(cabPage,id,value),
  show(view){if(!Object.hasOwn(SHOWN,view)||view==='edit'&&$('editCards').disabled)return false;if(panel==='settings')open('map');SHOWN[view]();return true;},
  updateAllowed:()=>state.get('carState')||state.get('deviceState')?.started===false?parkedNow(state.get('carState'),state.get('deviceState'))?'yes':'driving':'wait'};
applyChoices();open('map');void refreshDestination();void drivers.refresh();void linkGuide.read(true);
// The pages are laid out once, unseen, so that the first opening is as quick as the next ones
{
  const look=(panelId,page)=>()=>{
    const sheet=$('sheet'),host=$(panelId),style=sheet.getAttribute('style');if(!sheet.hidden)return;
    sheet.style.visibility='hidden';sheet.style.animation='none';sheet.hidden=host.hidden=false;const shown=pages.map(p=>p.hidden);if(page)for(const p of pages)p.hidden=p.dataset.page!==page;
    void sheet.offsetHeight;
    pages.forEach((p,i)=>{p.hidden=shown[i];});sheet.hidden=host.hidden=true;if(style===null)sheet.removeAttribute('style');else sheet.setAttribute('style',style);
  };
  setTimeout(()=>warmUp(window,[()=>{showChoices();},look('settingsPanel','cab'),look('settingsPanel','device'),look('settingsPanel','car'),look('tripsPanel'),look('signalPanel'),look('musicPanel')],
    ()=>touch.idle(1500)&&panel==='map'&&$('sheet').hidden&&!document.hidden),3500);
}
if(prefs.get('start')!=='map')open(prefs.get('start'));
resume();
