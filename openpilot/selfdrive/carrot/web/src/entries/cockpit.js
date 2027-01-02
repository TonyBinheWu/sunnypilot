import {installNavKeyboard} from '../features/cockpit/nav_keyboard.js';
import {installWidePages,installWideNavigation} from '../features/cockpit/wide_pages.js';
import {readWrap,SETTING,wrapText} from '../features/cockpit/wrap.js';
import {drawShowroom,preloadShowroom,showroomModels,paintOptions,showroomRevision} from '../features/cockpit/showroom.js';
import {inspectorCamera} from '../features/cockpit/vehicle_inspector.js';
import {VEHICLE_PAINTS} from '../features/cockpit/vehicle_paint.js';
import {createLivePanel,replaying} from '../features/cockpit/live_panel.js';
import {installConsole,CONSOLE_MEDIA} from '../features/cockpit/console.js';
import {PANORAMA_MEDIA, clusterChoice, cockpitPanes, tractionBatteryPercent} from '../features/cockpit/panorama.js';
import {createCockpitAccessories} from '../features/cockpit/accessories.js';
import {createDrivingIntent, intentText} from '../features/cockpit/driving_intent.js';
import {paintedVehicle,vehiclePaint} from '../features/cockpit/vehicle_paint.js';
import {createCockpitSceneActivity} from '../features/cockpit/scene_activity.js';
import {cockpitPerceptionReport,modelPerceptionSource} from '../features/cockpit/perception_status.js';
import {installCockpitDialogHeaders,closeEmbeddedDialog} from '../features/cockpit/interactions.js';
import {nightAppearance,readAppearance,setCockpitTextScale,tireLabels} from '../features/cockpit/appearance.js';
import {createKiaRenderer} from '../features/cockpit/kia_cluster.js';
import {createRearFraming} from '../features/cockpit/rear_framing.js';
import {signalIndicators} from '../features/drive/contents/vision/hud/traffic_signal.js';
import {createTunnelMotion} from '../features/cockpit/tunnel.js';
import {createLaneChangePath} from '../features/drive/contents/vision/lane_change_path.js';
import {cockpitTraffic} from '../features/cockpit/traffic.js';
import {createSteadyTracks,fading} from '../features/cockpit/steady_tracks.js';
import {parkVehicles} from '../features/cockpit/parked.js';
import {trackingReport} from '../features/drive/contents/vision/hud/perception_scene.js';
import {combineParking,vehicleParkingSource} from '../features/drive/contents/vision/hud/vehicle_parking.js';
import {parkingObservation,PARKING_VIEW} from '../features/drive/contents/vision/hud/parking_environment.js';
import {drawDrivingScene} from '../features/drive/contents/vision/hud/driving_scene.js';
import {createCockpitState,telemetry,cockpitHudPayload,compactInstruments,SERVICES,MODES} from '../features/cockpit/state.js';
import {drawCockpitVehicle,createVehicleSkinCache,selectedSkin,VEHICLE_SKINS} from '../features/cockpit/vehicle.js';
import {cockpitClock,assistStates} from '../features/cockpit/status_display.js';
import {vehicleLamps} from '../features/cockpit/vehicle_lamps.js';
import {installDisplayPreferences} from '../shared/web/display_preferences.js';
import {createGpuIconControl} from '../shared/web/gpu_icon.js';
installDisplayPreferences(window);
window.addEventListener('storage',event=>{if(event.key==='carrot_web_text_scale'){window.CarrotDisplayPreferences.apply();syncNavigationTextScale();}});
let reportAt=-Infinity;
const $=id=>document.getElementById(id),state=createCockpitState(),ctx=$('scene').getContext('2d');
installCockpitDialogHeaders(document);
const vehicleSkin=createVehicleSkinCache(window);
const accessories=createCockpitAccessories(document);
let paused=false;
const sceneActivity=createCockpitSceneActivity();
const kiaRenderer=createKiaRenderer(document);
const rearFraming=createRearFraming(),steadyTracks=createSteadyTracks();
let fadeTimer=null;
// Let the selected model and essential page bootstrap go first.
window.addEventListener('load',()=>{void preloadShowroom();},{once:true});
let preview3d=null,previewOwner=null;
function releasePreview(){preview3d?.destroy();preview3d=previewOwner=null;}
window.addEventListener('pagehide',event=>{
  if(event.persisted){preview3d?.pause();kiaRenderer.suspend();}
  else {releasePreview();kiaRenderer.destroy();}
});
let socket=null,retry=null,guard=null,failures=0,transportPhase='connecting',transportReason='',epoch=0,view='vision',primary='vision',busy=false,currentMode=null,coreReady=false,coreFaulted=false,dismissed=false,hudHadData=false;
const core=$('features'),nav=$('navigation'),titles={overview:'車機總覽',terminal:'終端機',navigation:'導航地圖',vision:'Carrot Vision',setting:'控制與設定',tools:'工具／診斷',logs:'行車紀錄'};
function syncNavigationTextScale(){try{if(nav.contentWindow.location.origin===location.origin)nav.contentWindow.CarrotDisplayPreferences?.apply({web_text_scale:Number(document.documentElement.dataset.textScale)||100});}catch{}}
let navKeys=null;
function closeNavigationSearch(restoreFocus = false) {
  navKeys?.hide();
  try {
    nav.contentDocument?.body.classList.remove('search-open');
    nav.contentDocument?.getElementById('query')?.blur?.();
  } catch {}
  $('searchNav').textContent = '搜尋目的地／最愛';
  $('searchNav').setAttribute('aria-expanded', 'false');
  document.body.dataset.mapSearch='false';
  if (restoreFocus) $('searchNav').focus();
}

function openNavigationSearch() {
  try {
    const doc = nav.contentDocument;
    const query = doc?.getElementById('query');
    if (!query) throw Error();
    doc.body.classList.add('search-open');
    $('searchNav').textContent = '返回地圖';
    $('searchNav').setAttribute('aria-expanded', 'true');
    document.body.dataset.mapSearch='true';
    if(navKeys)navKeys.open();
    else{query.readOnly=true;query.inputMode='none';query.focus();}
  } catch { status('請先等待導航頁載入。'); }
}
let retryFrame=null;
function status(text,retry=false,frame=core){retryFrame=retry ? frame : null;$('panelStatusText').textContent=text;$('panelStatus').hidden=!text;$('retryPanel').hidden=!retry;}
$('retryPanel').onclick=()=>{const frame=retryFrame;if(!frame)return;if(frame===core){coreLoadEpoch++;coreReady=false;coreFaulted=false;}status('正在重新載入功能頁…');frame.src=frame.src;};
function coreFailure(text){cancelLiveEntry();coreReady=false;coreFaulted=true;if(panes().content)status(text,true);}
function coreWindow(){try{return coreReady&&core.contentWindow.location.origin===location.origin?core.contentWindow:null;}catch{return null;}}
const livePanel=createLivePanel(document,coreWindow);
function exitLive(){
  if(!livePanel.active())return;
  livePanel.select(false);
  syncPanes();
  selectCore(visibleCore());
}
let liveEntry=null;
function cancelLiveEntry(){
  if(liveEntry===null)return;
  clearTimeout(liveEntry);
  liveEntry=null;
  status('');
}
$('ccLive').onclick=event=>{
  const fromFocus=expanded && view==='vision' && consoleLayout?.matches;
  if(livePanel.active() || (!fromFocus && document.body.dataset.consoleHome!=='true'))return;
  if(document.hidden){status('請將座艙切回前景後再點 Live View。');return;}
  // A projected WebView can still receive real touches after Activity.onPause.
  // A timer, frame load or scripted click must never wake a paused camera.
  if(paused){
    if(!event?.isTrusted){status('座艙已暫停，請回到座艙後再點 Live View。');return;}
    window.CarrotCockpit.resume();
  }
  const w=coreWindow();
  if(!w){
    if(coreFaulted){status('影像頁載入失敗，請重新載入。',true);return;}
    if(liveEntry!==null){cancelLiveEntry();return;}
    status('正在載入 Live View… 再點一次可取消。');
    liveEntry=setTimeout(()=>{
      liveEntry=null;
      status('影像頁載入逾時，請重新載入。',true);
    },8000);
    return;
  }
  if(replaying(w)){status('請先結束回放再開啟 Live View。');return;}
  updateCamera('');
  mirrorRequested=false;
  if(document.body.classList.contains('advanced-vision'))advancedVision(false);
  if(fromFocus){
    expanded=false;
    homeOverride=layoutChoice.value==='single';
  }
  livePanel.select(true);
  panel('vision');
  if(fromFocus)setLiveFull(true);
  void livePanel.connect();
  render();
};
$('ccLocal').onclick=exitLive;
function setLiveFull(value){
  if(!livePanel.active())return;
  if(value)closeNavigationSearch();
  livePanel.setFull(value);
  syncPanes();
}
$('ccLiveFull').onclick=()=>setLiveFull(document.body.dataset.liveFull!=='true');
document.addEventListener('visibilitychange',()=>{if(document.hidden){cancelLiveEntry();livePanel.stop();}});
let drivingOnDevice = false;
let mirrorRequested = false;
function useDeviceVision(){
  return mirrorRequested && drivingOnDevice && document.body.dataset.clusterStyle !== 'kia' && !document.body.classList.contains('advanced-vision');
}
function selectCore(next){const w=coreWindow();if(!w||typeof w.showPage!=='function')return false;const theme=w.document.getElementById('cockpitEmbeddedTheme');
  if(theme)theme.disabled=next==='setting';
  if(next!=='vision' && livePanel.active())livePanel.select(false);
  w.document.body.dataset.cockpitLive=String(next==='vision' && livePanel.active());
  const native = next==='vision' && useDeviceVision();
  document.body.dataset.deviceVision=String(native);
  const passive = next==='vision' && !native && !document.body.classList.contains('advanced-vision');
  const wasPassive = w.document.body.dataset.cockpitPassiveVision === 'true';
  w.document.body.dataset.cockpitPassiveVision = String(passive);
  w.CarrotCockpitSharedServices = passive && w.CarrotVisionRaw?.applyCompactFrames ? SERVICES : null;
  if (passive && !wasPassive && !livePanel.active() && !w.CarrotVisionReplay?.isActive?.() && w.CarrotVisionState?.active) {
    void w.CarrotVisionStop?.('return to local perception');
  }
  w.document.body.dataset.cockpitPanel=next;w.showPage(next==='vision'?(native?'deviceVision':'carrot'):next,false,null,true);w.CarrotVisionRaw?.syncDataActivity?.();w.CarrotVisionRaw?.markHudDirty?.();w.dispatchEvent?.(new w.Event('carrot:cockpitpanelchange'));return true;}
let appReturn = null;
let requestedSettings = null;
let modelsRequested = false;
let settingsVisit = 0;

function bindAppDialog(shortcut, dialog, open) {
  $(shortcut).onclick = () => {
    appReturn = {shortcut: $(shortcut), dialog: $(dialog), scroll: $('apps').scrollTop};
    $('apps').close();
    open();
  };
}

document.addEventListener('close', event => {
  if (!appReturn || event.target !== appReturn.dialog || event.target.open) return;
  const {shortcut, scroll} = appReturn;
  appReturn = null;
  $('apps').showModal();
  shortcut.focus({preventScroll: true});
  $('apps').scrollTop = scroll;
}, true);

function syncDock() {
  const logs = document.querySelector('.dock [data-panel="logs"]');
  const appsCurrent = ['tools','overview','terminal'].includes(view) || (view === 'logs' && !logs?.offsetWidth);
  $('appsButton').classList.toggle('selected', appsCurrent);
  $('appsButton').setAttribute('aria-current', appsCurrent ? 'page' : 'false');
  document.querySelectorAll('.dock [data-panel]').forEach(button => {
    button.setAttribute('aria-current', button.dataset.panel === view && button.offsetWidth !== 0 ? 'page' : 'false');
  });
}
window.addEventListener('resize',()=>{syncDock();if($('displaySettings').open)updateScreenInfo();});

const layoutChoice=$('cockpitLayout'), sourceChoice=$('cockpitSource'), mapChoice=$('cockpitMap');
function syncMapTheme() {
  const night=mapChoice.value==='night'||(mapChoice.value==='shell'&&document.body.classList.contains('night'));
  nav.contentDocument?.documentElement?.classList.toggle('cockpit-night',night);
}
for (const input of [layoutChoice,sourceChoice,mapChoice]) {
  try {
    const saved=localStorage.getItem(input.id);
    if ([...input.options].some(option=>option.value===saved)) input.value=saved;
  } catch {}
  input.onchange=()=>{
    try {localStorage.setItem(input.id,input.value);} catch {}
    if(input===layoutChoice){expanded=false;homeOverride=false;}
    document.body.dataset.cockpitLayout=layoutChoice.value;
    syncMapTheme();syncSplit();render();
  };
}
document.body.dataset.cockpitLayout=layoutChoice.value;
const cameraPane=$('cockpitCamera'), cameraImage=$('cockpitCameraImage'), cameraNotice=$('cockpitCameraNotice');
let cameraLens='', autoLens='wide', cameraRequest=null, nextImage=0, imageUrl=null;
function clearImage(){
  cameraImage.hidden=true;cameraImage.removeAttribute('src');
  if(imageUrl) URL.revokeObjectURL(imageUrl);
  imageUrl=null;
}
function updateCamera(lens){
  if(lens!==cameraLens){
    cameraRequest?.abort();cameraRequest=null;cameraLens=lens;nextImage=0;
    clearImage();cameraPane.hidden=!lens;document.body.classList.toggle('cockpit-camera-active',!!lens);
    cameraNotice.textContent=lens?'正在連接鏡頭…':'';
  }
  if(!lens||cameraRequest||performance.now()<nextImage)return;
  const request=new AbortController();
  cameraRequest=request;nextImage=performance.now()+270;
  const timer=setTimeout(()=>request.abort(),850);
  (async()=>{
    try{
      const res=await fetch('/api/cockpit/camera/'+lens,{headers:{'X-Cockpit-Preview':'1'},signal:request.signal,cache:'no-store'});
      if(!res.ok)throw Error(String(res.status));
      const blob=await res.blob();
      if(cameraRequest!==request)return;
      const previous=imageUrl;
      imageUrl=URL.createObjectURL(blob);cameraImage.src=imageUrl;cameraImage.hidden=false;
      if(previous)URL.revokeObjectURL(previous);
      cameraNotice.textContent=lens==='wide'?'廣角':'遠角';
    }catch(error){
      if(cameraRequest!==request)return;
      clearImage();cameraNotice.textContent=error.message==='403'?'請在車機啟用 Carrot Vision':'等待鏡頭即時影像…';
      nextImage=performance.now()+700;
    }finally{clearTimeout(timer);if(cameraRequest===request)cameraRequest=null;}
  })();
}
document.addEventListener('visibilitychange',()=>{if(document.hidden)updateCamera('');});
window.addEventListener('pagehide',()=>updateCamera(''));

const vehicleLayout=window.matchMedia?.(PANORAMA_MEDIA);
let expanded=false, homeOverride=false;
const consoleLayout=window.matchMedia?.(CONSOLE_MEDIA);
function restoreHome(){
  appReturn=null;
  for(const dialog of document.querySelectorAll('dialog[open]'))dialog.close();
  closeEmbeddedDialog(coreWindow());
  homeOverride=!!consoleLayout?.matches && layoutChoice.value==='single';
  mirrorRequested=false;
  if(livePanel.active())livePanel.select(false);
  if(document.body.classList.contains('advanced-vision'))advancedVision(false);
  expanded=false;
  panel('vision');
}
// Native modal dialogs make the surrounding top bar inert. Keep Home inside each one.
for(const dialog of document.querySelectorAll('dialog')){
  const head=dialog.querySelector('.cockpit-dialog-head') || dialog;
  const home=document.createElement('button');
  home.type='button';
  home.className='cc-dialog-home';
  home.setAttribute('aria-label','返回座艙首頁');
  home.innerHTML=$('ccHome').innerHTML+'首頁';
  home.onclick=restoreHome;
  head.prepend(home);
}
const updateConsole=installConsole(document,{
  focus(next){expanded=true;panel(next);},
  home:restoreHome,
  quick(action){
    const night=document.body.classList.contains('night');
    const mapNight=mapChoice.value==='night'||(mapChoice.value==='shell'&&night);
    if(action==='sync'){
      $('ccNight').setAttribute('aria-pressed',String(night));
      $('ccSplit').setAttribute('aria-pressed',String(homeOverride || layoutChoice.value!=='single'));
      $('ccDarkMap').setAttribute('aria-pressed',String(mapNight));
    }else if(action==='layout'){
      layoutChoice.value=!homeOverride && layoutChoice.value==='single'?'auto':'single';
      layoutChoice.onchange();
    }else if(action==='night'){
      document.querySelector(night?'[data-appearance="light"]':'[data-appearance="dark"]').click();
    }else if(action==='map'){
      mapChoice.value=mapNight?'day':'night';
      mapChoice.onchange();
    }else $(action).click();
  }
});
function panes() { return cockpitPanes(view, !expanded && (homeOverride && consoleLayout?.matches || layoutChoice.value!=='single') && vehicleLayout?.matches === true); }
function visibleCore() { return view==='navigation' ? (panes().split ? 'vision' : 'setting') : view; }
function syncPanes() {
  const {split, map, content} = panes();
  document.body.dataset.panorama = String(split);
  document.body.dataset.consoleHome=String(split && !!consoleLayout?.matches);
  if(livePanel.active() && document.body.dataset.consoleHome!=='true')exitLive();
  document.body.dataset.consoleFocus=String(expanded && ['vision','navigation'].includes(view));
  const showMap=map && document.body.dataset.liveFull!=='true';
  nav.hidden = !showMap;
  core.hidden = !content;
  $('searchNav').hidden = !showMap;
  $('miniNav').hidden = true;
  navigationView()?.setCockpitVisible?.(showMap && !paused && !document.hidden);
  try { nav.contentDocument?.documentElement.classList.toggle('cockpit-panorama', split); } catch {}
}
function syncSplit() {
  syncPanes();
  if (!panes().map && document.body.dataset.mapSearch==='true') closeNavigationSearch();
  if (!paused) selectCore(visibleCore());
}
vehicleLayout?.addEventListener?.('change',syncSplit);
consoleLayout?.addEventListener?.('change',syncPanes);
document.addEventListener('visibilitychange',syncPanes);
function panel(next){
  cancelLiveEntry();
  if(next!=='vision' && livePanel.active())livePanel.select(false);
  if (next !== 'vision' && document.body.classList.contains('advanced-vision')) advancedVision(false);
  appReturn = null;
  requestedSettings = null;
  if (next!=='tools') modelsRequested=false;
  settingsVisit++;
  $('resetView').hidden=next!=='vision';
  if(!titles[next])return;if(['navigation','vision'].includes(next))primary=next;view=next;document.body.dataset.panel=next;document.body.classList.remove('scene-full');syncPanes();$('visionTools').hidden=next!=='vision';$('vehicleButton').hidden=next!=='vision';$('panelTitle').textContent=titles[next];$('closePanel').hidden=['navigation','vision'].includes(next);
  if(next!=='navigation')closeNavigationSearch();
  document.querySelectorAll('button[data-panel]').forEach(b=>b.classList.toggle('selected',b.dataset.panel===next));
  $('shellPageName').textContent=next==='vision'?'駕駛視覺':titles[next];
  $('closePanel').textContent=primary==='navigation'?'返回導航':'返回駕駛';
  if(next==='vision'&&document.body.classList.contains('advanced-vision')){$('closePanel').hidden=false;$('closePanel').textContent='收起工具';}
  syncDock();
  if(next!=='navigation')status(selectCore(next)?'':coreFaulted?'功能頁尚未就緒，請確認車機連線後重新載入。':'正在載入現有功能；若持續無法開啟，請更新並重新啟動車機。',coreFaulted);else{selectCore(visibleCore());status('');void navigationView()?.refresh();}
}
let coreLoadEpoch=0;
core.addEventListener('load',()=>{
  livePanel.select(false);
  sceneActivity.release();coreReady=false;coreFaulted=false;let attempts=0;const token=++coreLoadEpoch;
  const ready=()=>{if(token!==coreLoadEpoch)return;try{const w=core.contentWindow;if(w.location.origin!==location.origin)throw Error('origin');
    if(typeof w.showPage!=='function'||!w.document.documentElement.hasAttribute('data-carrot-bootstrapped')){
      if(w.__CARROT_BOOTSTRAP__?.intro?.shouldShow){if(view!=='setting')panel('setting');$('panelTitle').textContent='首次引導設定';status('');setTimeout(ready,500);return;}
      if(++attempts<40)setTimeout(ready,250);else coreFailure('功能頁尚未就緒。請確認車機連線後重新載入。');return;
    }
    coreReady=true;coreFaulted=false;
    // Use the local mesh, finish and paint in Overview.
    w.CarrotCockpitVehiclePreview=(context)=>{
      const skin=currentShowroomSkin;
      if(!skin)return false;
      const {width,height}=context.canvas;
      return drawShowroom(context,inspectorCamera(width,height,.96,.22),skin);
    };
    w.addEventListener('carrot:devicescreenunavailable', event => {
      if (coreWindow()!==w || ![403,404].includes(event.detail) || document.body.dataset.deviceVision!=='true') return;
      mirrorRequested=false;
      selectCore(visibleCore());
    });
    selectCore(paused?'setting':visibleCore());status('');
    if(liveEntry!==null){
      cancelLiveEntry();
      if(!document.querySelector('dialog[open]') && document.body.dataset.mapSearch!=='true')$('ccLive').onclick();
    }
    w.addEventListener('carrot:managementnavigate', event => {
      if (event.detail==='models') openModels();
      else if (event.detail==='deviceVision') {mirrorRequested=drivingOnDevice;panel('vision');}
      else if (event.detail==='carrot') { panel('vision'); advancedVision(true); }
      else if (Object.hasOwn(titles,event.detail)) panel(event.detail);
    });
    if (modelsRequested && view==='tools') openModels();
    if(requestedSettings && view==='setting')void openSettingsDestination(w,requestedSettings);
    const navLink=w.document.querySelector('#toolsPrimaryActions a[href="/navigation"]');
    if(navLink)navLink.onclick=event=>{if(event.button||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;event.preventDefault();panel('navigation');};
    if(!w.document.getElementById('cockpitEmbeddedTheme')){
      const link=w.document.createElement('link');link.id='cockpitEmbeddedTheme';link.disabled=visibleCore()==='setting';link.rel='stylesheet';link.href=$('embeddedStyle').href;w.document.head.append(link);
    }
    if(!w.document.getElementById('ccSettingsTheme')){
      const sheet=w.document.createElement('link');
      sheet.id='ccSettingsTheme';sheet.rel='stylesheet';sheet.href=$('ccSettingsStyle').href;
      w.document.head.append(sheet);
    }
    installWidePages(w.document);
    if(!w.document.getElementById('cockpitSettingsFrame')){
      const style=w.document.createElement('style');style.id='cockpitSettingsFrame';
      style.textContent='html:has(body[data-cockpit-panel="setting"]){--app-nav-left-gap:0px;--app-nav-bottom-gap:0px;--nav-bar-height:0px;--nav-bar-height-desktop:0px;--nav-rail-width:0px}body[data-cockpit-panel="setting"] .topbar{display:none}';
      w.document.head.append(style);
    }
    w.document.documentElement.classList.toggle('cockpit-night',document.body.classList.contains('night'));
  }catch{coreFailure('無法載入功能面板，請確認車機連線後重試。');}};ready();
});
core.addEventListener('error',()=>coreFailure('功能頁載入失敗，請重新載入。'));
nav.addEventListener('error',()=>{if(panes().map)status('導航頁載入失敗，請重新載入。',true,nav);});
nav.addEventListener('load',()=>{navKeys=null;try{
  const d=nav.contentDocument;if(nav.contentWindow.location.origin!==location.origin)return;
  syncPanes();
  const navStyle=d.createElement('link');navStyle.rel='stylesheet';navStyle.href=$('navigationStyle').href;
  const style=d.createElement('style');style.textContent=`:root{color-scheme:light;background:#e8e9eb;color:#252a30}body{background:#e8e9eb}main{padding:0;max-width:none}header{display:none}.layout{display:block}.layout>section:first-child{border:0;border-radius:0;padding:0;background:#e8e9eb}.map-frame{height:calc(100vh - 28px);height:calc(100dvh - 28px);aspect-ratio:auto;background:#e8e9eb}small,.note{color:#68717c}small{font-size:9px;padding:4px}.layout>section:nth-child(2){position:fixed;top:12px;left:12px;right:12px;max-height:calc(100vh - 24px);max-height:calc(100dvh - 24px);overflow:auto;box-shadow:0 6px 28px #0003;background:#fff;border:1px solid #dadde2;color:#252a30;display:none}body.search-open .layout>section:nth-child(2){display:block}input,button{background:#f4f5f6;border-color:#d5d9df;color:#252a30}#map{object-fit:contain}h2{font-size:16px}html.cockpit-night,html.cockpit-night body,html.cockpit-night .map-frame,html.cockpit-night .layout>section:first-child{background:#17191e;color:#e7ebf1}html.cockpit-night .layout>section:nth-child(2){background:#24272d;color:#e7ebf1}html.cockpit-night input,html.cockpit-night button{background:#343943;color:#e7ebf1}html,body,main,.layout{height:100%;min-height:0}.layout>section:first-child{height:100%;display:flex;flex-direction:column;min-height:0}.map-frame{flex:1;min-height:0;height:auto;aspect-ratio:auto}#mapStatus{font-size:12px;line-height:1.6;padding:12px}#mapAttribution{flex:none;font-size:9px;line-height:1.4;padding:3px 5px;overflow-wrap:anywhere;color:#62666d}#mapAttribution a{color:inherit}html.cockpit-night #mapAttribution{color:#b4b6ba}`;d.head.append(style);d.documentElement.classList.toggle('cockpit-night',document.body.classList.contains('night'));
  d.head.append(navStyle);syncMapTheme();
  installWideNavigation(d);
  navKeys=installNavKeyboard(d);
  const mapStatus=d.getElementById('mapStatus');
  if(mapStatus)d.getElementById('mapAttribution')?.before(mapStatus);
  d.addEventListener('keydown',event=>{
    if(event.key==='Escape' && d.body.classList.contains('search-open') && !event.isComposing && !event.defaultPrevented){
      event.preventDefault();if(!navKeys?.back())closeNavigationSearch(true);
    }
  });
  nav.contentWindow.addEventListener("carrot-navigation-started",()=>{closeNavigationSearch();});
  syncNavigationTextScale();
}catch{if(panes().map)status('導航頁面無法載入。',true,nav);}});
function showVehicle(){$('vehicleDetails').showModal();void navigationView()?.refresh();}
if($('vehicleDock'))$('vehicleDock').onclick=showVehicle;
async function openSettingsDestination(w,destination){
  requestedSettings=null;
  const visit=settingsVisit;
  try{
    await w.loadSettings();
    if(view!=='setting'||visit!==settingsVisit||w!==coreWindow())return;
    await w.switchSettingTab('carrot');
    if(view!=='setting'||visit!==settingsVisit||w!==coreWindow())return;
    if(destination==='sound')w.selectGroup('SYS_SOUND',true);
    else{
      w.exitSettingInlineSearchSurface();
      w.showSettingScreen('groups',false);
      w.history.replaceState({page:'setting',screen:'groups'},'');
    }
  }catch{if(view==='setting'&&visit===settingsVisit)status('無法載入設定，請確認連線後重試。',true);}
}
function requestSettings(destination){
  if(coreReady)void openSettingsDestination(coreWindow(),destination);
  else requestedSettings=destination;
}
function openSound(){panel('setting');requestSettings('sound');}
function backInSettings(w){
  if(!w)return false;
  const doc=w.document, entry=w.history?.state;
  if(doc.getElementById('settingFabMenu')?.classList.contains('is-open')){
    w.closeSettingFabMenu();return true;
  }
  if(entry?.page==='setting'&&(entry.search||entry.screen==='detail'||(entry.screen==='items'&&!doc.getElementById('pageSetting')?.classList.contains('setting-layout-split')))){
    w.history.back();return true;
  }
  if(doc.getElementById('carrotTabContent')?.classList.contains('is-inline-search')){
    w.exitSettingInlineSearchSurface();return true;
  }
  return false;
}
$('soundDock').onclick=openSound;$('soundShortcut').onclick=()=>{$('apps').close();openSound();};
$('visionTools').onclick=()=>{$('visionSettingFeedback').textContent='';$('visionSettings').showModal();};
bindAppDialog('visionShortcut','visionSettings',()=>$('visionTools').onclick());
$('vehicleButton').onclick=showVehicle;
$('resetView').onclick=()=>{kiaRenderer.resetDrive();coreWindow()?.CarrotVisionView?.reset();};
$('resetViewSetting').onclick=()=>{const api=coreWindow()?.CarrotVisionView;if(!api)return;kiaRenderer.resetDrive();api.reset();$('visionSettingFeedback').textContent='已將駕駛視覺回到前方。';};
bindAppDialog('vehicleShortcut','vehicleDetails',showVehicle);
bindAppDialog('profileShortcut','profiles',()=>$('profile').onclick());
$('deviceMirror').onclick=()=>{
  exitLive();
  mirrorRequested=!mirrorRequested && drivingOnDevice;
  $('visionSettings').close();
  if(document.body.classList.contains('advanced-vision')) advancedVision(false);
  panel('vision');
};
function advancedVision(open){
  if(open){exitLive();mirrorRequested=false;}
  coreWindow()?.document.body.classList.toggle('cockpit-vision-tools',open);document.body.classList.toggle('advanced-vision',open);
  selectCore(visibleCore());
  $('closePanel').hidden=!open;$('closePanel').textContent='收起工具';
}
$('advancedVisionTools').onclick=()=>{
  $('visionSettings').close();panel('vision');const w=coreWindow();
  if(w)advancedVision(!document.body.classList.contains('advanced-vision'));
};
$('openIntersection').onclick=()=>{
  const dialog=$('intersectionDialog');dialog.querySelector('iframe').src='/intersection.html';dialog.showModal();
};
$('intersectionDialog').addEventListener('close',()=>$('intersectionDialog').querySelector('iframe').removeAttribute('src'));
$('openBev').onclick=async()=>{
  const w=coreWindow();if(!w)return;const next=w.CarrotWebSettingsState?.vision_presentation==='bev'?'tesla':'bev';
  try{await w.setWebSettingByKey('vision_presentation',next);$('visionSettingFeedback').textContent=next==='bev'?'已切換為俯視視角。':'已切換為道路視角。';}
  catch{$('visionSettingFeedback').textContent='視角設定未確認，請重新查看。';}
};
$('visionDiagnosis').onclick=()=>{appReturn=null;$('visionSettings').close();window.CarrotSelfDiagnostics.open?.();};
$('retryDetection').onclick=()=>{
  const api=coreWindow()?.CarrotVisionPerception;
  if(!api){$('visionSettingFeedback').textContent='請先等待座艙視覺載入。';return;}
  api.retry();$('visionSettingFeedback').textContent='已重新初始化已啟用的辨識模型；未啟用項目保持關閉。';
};
let savingVision=false;
for(const [id,key] of [['detectionObjects','vision_object_detection'],['detectionRoad','vision_road_detection'],['detectionEnvironment','vision_environment_occupancy']])$(id).onchange=async()=>{
  if(savingVision)return;const w=coreWindow(),value=$(id).checked;
  savingVision=true;$('detectionEnvironment').disabled=true;$('detectionObjects').disabled=true;$('detectionRoad').disabled=true;
  try{if(typeof w?.setWebSettingByKey!=='function')throw Error();await w.setWebSettingByKey(key,value);
    if(w.CarrotWebSettingsState?.[key]!==value)throw Error();
    $('visionSettingFeedback').textContent='辨識開關已儲存；模型狀態請見上方。';
  }catch{$('visionSettingFeedback').textContent='設定未確認，請確認連線後重試；不會自動重送。';}
  finally{savingVision=false;$('detectionEnvironment').disabled=false;$('detectionObjects').disabled=false;$('detectionRoad').disabled=false;}
};
$('searchNav').onclick = () => {
  if (nav.contentDocument?.body.classList.contains('search-open')) closeNavigationSearch(true);
  else openNavigationSearch();
};
function openModels(){
  $('apps').close();
  panel('tools');
  const w=coreWindow();
  modelsRequested=!w;
  w?.CarrotCockpitModels?.();
}
$('drivingModelsShortcut').onclick=openModels;
$('appsButton').onclick=()=>{
  const apps = $('apps');
  apps.showModal();
  apps.scrollTop = 0;
};
document.querySelectorAll('button[data-panel]').forEach(button => button.onclick = () => {
  const next = button.dataset.panel;
  const fromApps = button.closest?.('#apps');
  if (fromApps) $('apps').close();
  if(fromApps && next==='navigation' && document.body.dataset.consoleHome==='true')expanded=true;
  const trip = next === 'navigation' ? navigationView()?.snapshot() : null;
  panel(!fromApps && next === 'setting' && view === 'setting' ? primary : next);
  if(fromApps && next==='setting')requestSettings('catalog');
  if (trip?.known && !trip.busy && !trip.active && !trip.mapReady) openNavigationSearch();
});
// Every road-view entry uses the same camera/classification renderer. The old
// parent-only expansion had model/radar data but no classified camera objects.
function expand(){
  if($('apps').open && document.body.dataset.consoleHome==='true')expanded=true;
  $('apps').close();panel('vision');
}
$('expand').onclick=expand;$('sceneMode').onclick=expand;
function selectClusterStyle(style) {
  document.body.dataset.clusterStyle=style==='kia'?'kia':'standard';
  for(const button of document.querySelectorAll('button[data-cluster-style]')){
    const selected=button.dataset.clusterStyle===document.body.dataset.clusterStyle;
    button.setAttribute('aria-pressed',String(selected));
    button.classList.toggle('current',selected);
  }
}
let clusterStyle=null;
try { clusterStyle=localStorage.getItem('carrot_cockpit_cluster_style'); } catch {}
function syncClusterStyle(){selectClusterStyle(clusterChoice(clusterStyle,consoleLayout?.matches));}
syncClusterStyle();
consoleLayout?.addEventListener?.('change', syncClusterStyle);
document.querySelectorAll('button[data-cluster-style]').forEach(button=>button.onclick=()=>{
  clusterStyle=button.dataset.clusterStyle;
  syncClusterStyle();
  try { localStorage.setItem('carrot_cockpit_cluster_style',button.dataset.clusterStyle); } catch {}
});
let appearance=readAppearance(localStorage,consoleLayout?.matches?'dark':'light'),appliedAppearance=null,appliedNight=null;
function applyAppearance(){
  const night=nightAppearance(appearance);if(appearance===appliedAppearance&&night===appliedNight)return;appliedAppearance=appearance;appliedNight=night;document.body.classList.toggle('night',night);
  coreWindow()?.document.documentElement.classList.toggle('cockpit-night',night);
  syncMapTheme();
  document.querySelectorAll('[data-appearance]').forEach(b=>{const selected=b.dataset.appearance===appearance;b.classList.toggle('current',selected);b.setAttribute('aria-pressed',String(selected));});
}
const layoutVersion=22;
function updateScreenInfo(){
  const mode=consoleLayout?.matches?(layoutChoice.value==='single'?'單頁':'雙格'):'精簡';
  $('viewportInfo').textContent='座艙 '+layoutVersion+' · '+mode+' · '+window.innerWidth+' × '+window.innerHeight+' CSS px · '+(window.devicePixelRatio||1).toFixed(2)+' 倍';
}
layoutChoice.addEventListener('change',updateScreenInfo);
let gpuIcon=null,deviceType='mici';
function showGpuIcon(){
  const frame=coreWindow();
  gpuIcon??=createGpuIconControl(document,{device:()=>deviceType,get:key=>coreWindow()?.getWebSettingByKey?.(key),
    set:async values=>{const core=coreWindow();if(typeof core?.setWebSettingByKey!=='function')throw Error('offline');for(const [key,value] of Object.entries(values))await core.setWebSettingByKey(key,typeof value==='number'?String(value):value);},
    labels:{title:'GPU 圖示',wheel:'方向盤圖示',both:'GPU 與方向盤圖示',together:'一起縮放',apart:'分開縮放',smaller:'縮小',larger:'放大',reset:'恢復預設',saved:'已套用到車機',failed:'未能儲存，請確認車機連線',note:'拖曳時，C3X／C4 行車畫面上的圖示會同步變化。C4 的方向盤亮綠色表示橫向控制中。'}});
  if(!gpuIcon.element.isConnected)$('gpuIconPanel').append(gpuIcon.element);
  gpuIcon.update();
  frame?.fetch?.('/api/params_bulk?names=DeviceType',{cache:'no-store'}).then(r=>r.json()).then(d=>{if(d.values?.DeviceType){deviceType=d.values.DeviceType;gpuIcon.update();}}).catch(()=>{});
}
function displaySettings(){updateScreenInfo();showGpuIcon();const scale=Number(coreWindow()?.getWebSettingByKey?.('web_text_scale'));document.querySelectorAll('button[data-text-scale]').forEach(b=>{const selected=Number(b.dataset.textScale)===scale;b.classList.toggle('current',selected);b.setAttribute('aria-pressed',String(selected));});$('displayStatus').textContent=Number.isFinite(scale)&&scale>0?`目前字體比例 ${scale}%`:'正在等待車機提供字體設定。';$('displaySettings').showModal();}
$('theme').onclick=displaySettings;bindAppDialog('displayShortcut','displaySettings',displaySettings);
document.querySelectorAll('[data-appearance]').forEach(b=>b.onclick=()=>{appearance=b.dataset.appearance;try{localStorage.setItem('carrot_cockpit_appearance',appearance);}catch{}applyAppearance();});
let currentShowroomSkin=null;
// Keep the preview beside the controls on short projected displays.
const displayDialog=$('displaySettings');
const paintFocus=document.createElement('button');
paintFocus.type='button';
paintFocus.id='paintFocus';
paintFocus.setAttribute('aria-controls','paintPanel');
displayDialog.querySelector?.('.cockpit-dialog-head form')?.before(paintFocus);
function focusPaint(on){
  displayDialog.classList.toggle('paint-focus',on);
  displayDialog.scrollTop=0;
  paintFocus.textContent=on?'返回顯示設定':'車色與彩繪';
}
paintFocus.onclick=()=>{focusPaint(!displayDialog.classList.contains('paint-focus'));render();};
displayDialog.addEventListener('close',()=>focusPaint(false));
focusPaint(false);
let savingPaint=false,previewKey='',decoration=paintOptions();
try{decoration=paintOptions(localStorage.getItem('carrot_showroom_finish'),localStorage.getItem('carrot_showroom_livery'));}catch{}
const finishButtons=document.querySelectorAll('[data-finish]');
const liveryButtons=document.querySelectorAll('[data-livery]');
function setDecoration(finish,livery){
  decoration=paintOptions(finish,livery);
  try{
    localStorage.setItem('carrot_showroom_livery',decoration.livery);
    localStorage.setItem('carrot_showroom_finish',decoration.finish);
  }catch{$('vehiclePaintStatus').textContent='儲存空間無法使用，塗裝僅本次有效';}
  render();
}
for(const button of finishButtons)button.onclick=()=>setDecoration(button.dataset.finish,decoration.livery);
for(const button of liveryButtons)button.onclick=()=>setDecoration(decoration.finish,button.dataset.livery);
const swatches=[];
for(const [id,color] of Object.entries(VEHICLE_PAINTS)){
  const button=document.createElement('button');
  const label=document.querySelector('#vehiclePaint option[value="'+id+'"]')?.textContent||id;
  button.type='button';button.setAttribute('aria-label',label);button.title=label;
  button.setAttribute('style','--paint:'+color);button.onclick=()=>savePaint(id);
  $('ccSwatches').append(button);swatches.push([id,button]);
}
function updatePaintPreview(skin,lamps){
  if(!$('displaySettings').open)return;
  const canvas=$('paintPreview');
  const w=canvas.clientWidth*2,h=canvas.clientHeight*2;
  if(!w||!h)return;
  const key=[w,h,skin.id,skin.paint,skin.paintId,skin.finish,skin.livery,skin.wrap&&wrapText(skin.wrap),showroomRevision(),savingPaint,JSON.stringify(lamps)].join('/');
  if(key===previewKey)return;
  previewKey=key;
  canvas.width=w;canvas.height=h;
  const ctx=canvas.getContext('2d'),project=inspectorCamera(w,h,.89,.28);
  const available=drawShowroom(ctx,project,skin,lamps);
  if(!available)drawCockpitVehicle(ctx,project,{skin,lamps});
  for(const button of finishButtons){
    if(button.dataset.finish==='roof')button.textContent=skin.style==='sorento'?'全景天窗':'黑車頂';
    button.disabled=!available||!!skin.wrap;
    button.setAttribute('aria-pressed',String(available&&!skin.wrap&&button.dataset.finish===decoration.finish));
  }
  for(const button of liveryButtons){
    button.disabled=!available||!!skin.wrap;
    button.setAttribute('aria-pressed',String(available&&!skin.wrap&&button.dataset.livery===decoration.livery));
  }
  for(const [id,button] of swatches){
    button.disabled=savingPaint;button.setAttribute('aria-pressed',String(id===skin.paintId));
  }
  $('finishHelp').textContent=skin.wrap?'目前使用貼膜中心的外觀，請到那裡修改':available?showroomModels[skin.id]+' · 彩繪保留在此裝置':'簡化外觀 · 進階塗裝需載入展示模型';
}
function showPaint(value){
  const id=vehiclePaint(value);
  $('vehiclePaint').value=Object.hasOwn(VEHICLE_PAINTS,id)?id:'custom';
  if(!Object.hasOwn(VEHICLE_PAINTS,id)&&document.activeElement!==$('customPaint'))$('customPaint').value=id;
}
const modelSelect=$('vehicleModel');
for(const model of Object.values(VEHICLE_SKINS)){
  const option=document.createElement('option');
  option.value=model.id;
  option.textContent=model.name;
  modelSelect.append(option);
}
modelSelect.onchange=async()=>{
  const core=coreWindow();modelSelect.disabled=true;
  try{
    if(!core?.setWebSettingByKey)throw Error();
    await core.setWebSettingByKey('vision_vehicle_model',modelSelect.value);
    if(core.getWebSettingByKey('vision_vehicle_model')!==modelSelect.value)throw Error();
    $('vehiclePaintStatus').textContent='已儲存本車模型';
  }catch{$('vehiclePaintStatus').textContent='模型設定未儲存';}
  finally{modelSelect.disabled=false;modelSelect.value=core?.getWebSettingByKey?.('vision_vehicle_model')||'auto';render();}
};
$('vehiclePaint').onchange=()=>savePaint($('vehiclePaint').value==='custom'?$('customPaint').value:$('vehiclePaint').value);
$('customPaint').onchange=()=>savePaint($('customPaint').value);
async function savePaint(color){
  const value=vehiclePaint(color),core=coreWindow();if(savingPaint)return;
  if(!core?.setWebSettingByKey){$('vehiclePaintStatus').textContent='正在等待車機連線，請稍後重試';showPaint(core?.getWebSettingByKey?.('vision_vehicle_color'));return;}
  savingPaint=true;$('vehiclePaint').disabled=$('customPaint').disabled=true;
  for(const [,button] of swatches)button.disabled=true;
  try{await core.setWebSettingByKey('vision_vehicle_color',value);if(core.getWebSettingByKey('vision_vehicle_color')!==value)throw Error();$('vehiclePaintStatus').textContent='已儲存車身顏色';}
  catch{$('vehiclePaintStatus').textContent='顏色未確認，請檢查連線後重試';}
  finally{
    savingPaint=false;$('vehiclePaint').disabled=$('customPaint').disabled=false;
    for(const [,button] of swatches)button.disabled=false;
    showPaint(core.getWebSettingByKey('vision_vehicle_color'));
    render();
  }
};
let savingDisplay=false;
document.querySelectorAll('button[data-text-scale]').forEach(b=>b.onclick=async()=>{
  if(savingDisplay)return;savingDisplay=true;const buttons=document.querySelectorAll('button[data-text-scale]');buttons.forEach(x=>x.disabled=true);
  try{const saved=await setCockpitTextScale(coreWindow(),window,Number(b.dataset.textScale));syncNavigationTextScale();buttons.forEach(x=>{const selected=Number(x.dataset.textScale)===saved;x.classList.toggle('current',selected);x.setAttribute('aria-pressed',String(selected));});$('displayStatus').textContent=`已儲存字體比例 ${saved}%`;}
  catch{$('displayStatus').textContent='設定未確認，請等待車機連線後重試；不會自動重送。';}
  finally{savingDisplay=false;buttons.forEach(x=>x.disabled=false);}
});
$('closePanel').onclick=()=>{if(view==='vision'&&document.body.classList.contains('advanced-vision'))advancedVision(false);else panel(primary);};$('miniNav').onclick=()=>panel('navigation');
$('routeOpen').onclick=()=>{$('vehicleDetails').close();panel('navigation');};$('routeSearch').onclick=()=>{$('vehicleDetails').close();panel('navigation');$('searchNav').onclick();};
$('routeEnd').onclick=async()=>{const api=navigationView();if(!api){$('routeFeedback').textContent='導航頁尚未就緒，請先開啟導航。';return;}
  if(api.snapshot().busy)return;$('routeFeedback').textContent='正在結束當前導航…';
  try{const result=await api.end();$('routeFeedback').textContent=result.ended?'已結束當前導航；外部導航須在來源 App 結束。':'目前沒有導航目的地。';}
  catch(error){$('routeFeedback').textContent=`未確認結束：${error.message||'請確認連線後重新查看導航狀態。'}`;}
};
// Read the local destination even when the wide-screen map is collapsed.
setInterval(() => {
  if (!paused && !document.hidden && panes().map) void navigationView()?.refreshIfDue?.();
}, 5000);
function navigationView(){try{return nav.contentWindow.location.origin===location.origin?nav.contentWindow.CarrotNavigationView:null;}catch{return null;}}
applyAppearance();

window.CarrotAndroidVision={sync:()=>!dismissed,exit:()=>{dismissed=true;return true;}};
window.CarrotSelfDiagnostics={open:()=>{panel('tools');return coreWindow()?.CarrotSelfDiagnostics?.open?.();}};
window.CarrotLocalVoice=new Proxy({}, {get(_target,key){
  const api=coreWindow()?.CarrotLocalVoice,fn=api?.[key];if(typeof fn!=='function')return undefined;
  return (...args)=>{if(['findSettings','setValue','setResultValue'].includes(key))panel('setting');return fn.apply(api,args);};
}});
const previewPath = createLaneChangePath(),previewTunnel = createTunnelMotion();
const drivingIntent = createDrivingIntent((url, options) => fetch(url, options));
function displayIntent() {
  // A partial planner response can still carry valid object or navigation
  // updates. Absent measurements can come from fresh compact carState; explicit
  // null is the planner withdrawing that field, including an invalid road sign.
  return {...compactInstruments(state, performance.now()), ...drivingIntent.read(), rainbow: drivingIntent.rainbow()};
}
// The car's own cameras cover the cockpit for a while. The connection stays open for that long, everything else rests.
const AWAY=180000;let leaving=null;
function rest(){
  const w=coreWindow();
  if(w?.CarrotCockpitSharedServices && !w.CarrotVisionReplay?.isActive?.() && w.CarrotVisionReplay?.status?.()?.active!==true) w.CarrotVisionRaw?.clearState?.();
  drivingOnDevice=false;mirrorRequested=false;drivingIntent.clear();kiaRenderer.pause();preview3d?.pause();sceneActivity.release();
  leaving??=setTimeout(()=>{leaving=null;if(paused||document.hidden)disconnect();},AWAY);
}
function disconnect(){
  clearTimeout(leaving);leaving=null;
  const w=coreWindow();
  if(w?.CarrotCockpitSharedServices && !w.CarrotVisionReplay?.isActive?.() && w.CarrotVisionReplay?.status?.()?.active!==true) w.CarrotVisionRaw?.clearState?.();
  drivingOnDevice=false;mirrorRequested=false;drivingIntent.clear();kiaRenderer.pause();preview3d?.pause();sceneActivity.release();epoch++;clearTimeout(retry);retry=null;guard?.stop();guard=null;const old=socket;socket=null;if(old){old.onclose=null;old.onerror=null;old.onmessage=null;try{old.close();}catch{}}state.clear();}
function connect(){
  if(paused||document.hidden||socket||retry)return;const token=epoch;transportPhase='connecting';
  let ws;try{ws=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}/ws/compact_state?services=${SERVICES.join(',')}`);}catch{scheduleReconnect('connect-failed');return;}
  socket=ws;ws.binaryType='arraybuffer';const opened=performance.now();
  function lost(reason){if(socket!==ws||token!==epoch)return;disconnect();scheduleReconnect(reason);}
  guard=window.CarrotCompactConnection.watch(ws,lost,{active:()=>socket===ws&&token===epoch});
  ws.onmessage=e=>{if(socket!==ws||token!==epoch)return;if(paused||document.hidden){guard.received();return;}try{
    if(typeof e.data==='string'){const hello=JSON.parse(e.data);if(hello.type==='pong')return;if(hello.mode!=='carrot-state-v1')throw Error('protocol');guard.received();transportPhase='connected';return;}
    if(e.data.byteLength>1024*1024)throw Error('size');
    const frames = window.CarrotVisionCompact.decodeFrames(e.data).filter(frame=>state.accept(frame));
    const w = coreWindow();
    if (frames.length && w?.CarrotCockpitSharedServices && !w.CarrotVisionReplay?.isActive?.() &&
        w.CarrotVisionReplay?.status?.()?.active !== true && !paused && visibleCore()==='vision') {
      w.CarrotVisionRaw.applyCompactFrames(frames, {reason:'cockpit perception', cockpitShared:true});
    }
    guard.received();transportPhase='connected';transportReason='';if(performance.now()-opened>30000)failures=0;
  }catch{lost('format-error');}};
  ws.onerror=()=>lost('network-error');ws.onclose=()=>lost('socket-closed');
}
function scheduleReconnect(reason){
  if(paused||document.hidden||retry)return;transportPhase='retrying';transportReason=reason;failures++;
  const delay=Math.min(15000,1000*2**Math.min(failures-1,4));
  retry=setTimeout(()=>{retry=null;connect();},delay);
}
function reconnect(){disconnect();failures=0;if(!paused&&!document.hidden)connect();}
function resumeDisplay(){
  if(paused||document.hidden)return;
  clearTimeout(leaving);leaving=null;
  if(socket?.readyState>1)disconnect();
  connect();
  render();
}
document.addEventListener('visibilitychange',()=>{
  if(document.hidden){rest();kiaRenderer.suspend();}
  else resumeDisplay();
});
window.addEventListener('pagehide',()=>{cancelLiveEntry();livePanel.stop();disconnect();});window.addEventListener('pageshow',resumeDisplay);window.addEventListener('online',reconnect);
$('connection').onclick=()=>{$('connectionDetails').showModal();};
$('retryConnection').onclick=()=>{reconnect();coreWindow()?.CarrotVisionRaw?.reconnect?.();};
function render(){
  if(paused||document.hidden)return;vehicleSkin.refresh();const choice=coreWindow()?.getWebSettingByKey?.("vision_vehicle_model")||"auto";if(!modelSelect.disabled&&document.activeElement!==modelSelect)modelSelect.value=choice;const wrapped=readWrap(coreWindow()?.getWebSettingByKey?.(SETTING));const skin=paintedVehicle(selectedSkin(vehicleSkin.current(),choice),coreWindow()?.getWebSettingByKey?.("vision_vehicle_color"));Object.assign(skin,decoration,wrapped?{wrap:wrapped}:null);currentShowroomSkin=skin;$('vehicleSkinStatus').textContent=`${skin.manual?'手動選擇':skin.identity?'自動選擇':'車型未確認'} · ${skin.name}（示意）`;$('skinLabel').textContent=skin.name+' · 示意外觀';if(!savingPaint&&document.activeElement!==$('vehiclePaint'))showPaint(skin.paintId);const t=telemetry(state),model=state.get('modelV2'),radar=state.get('radarState');
  const frameWindow=coreWindow();
  const started = state.get('deviceState')?.started;
  drivingOnDevice=started===true && !t.parked;
  if(!drivingOnDevice) mirrorRequested=false;
  const mirror=$('deviceMirror');
  mirror.disabled=!drivingOnDevice;
  mirror.textContent=mirrorRequested?'返回本機 3D':'顯示車機畫面';
  mirror.setAttribute('aria-pressed', String(mirrorRequested));
  const vision = visibleCore()==='vision';
  const native = vision && useDeviceVision();
  if(frameWindow && document.body.dataset.deviceVision!==String(native)) selectCore(visibleCore());
  const webVision = vision && !native;
  $('ccLive').setAttribute('aria-busy',String(!frameWindow && !coreFaulted));
  if(livePanel.active())livePanel.update();
  const lensCar=state.get('carState'), age=performance.now()-state.stamp('carState');
  if(lensCar?.canValid&&!lensCar.canTimeout&&!lensCar._sourceInvalid&&age>=0&&age<=500&&Number.isFinite(lensCar.vEgo)){
    if(lensCar.vEgo*3.6>=50)autoLens='road';
    else if(lensCar.vEgo*3.6<=40)autoLens='wide';
  }
  const selected=sourceChoice.value;
  updateCamera(!livePanel.active()&&!paused&&webVision&&!document.body.classList.contains('advanced-vision')&&selected!=='scene'?(selected==='speed'?autoLens:selected):'');
  const previewBounds = $('scene-surface').getBoundingClientRect();
  const previewVisible = !vision && previewBounds.width > 0 && previewBounds.height > 0;
  drivingIntent.update(!paused && transportPhase === 'connected' && (webVision || previewVisible));
  const intent = displayIntent();
  if (frameWindow) frameWindow.CarrotCockpitDrivingIntent = displayIntent;
  const kiaCluster=!livePanel.active()&&view==='vision' && document.body.dataset.clusterStyle==='kia' && !document.body.classList.contains('advanced-vision');
  sceneActivity.sync(frameWindow,!kiaCluster&&webVision&&!document.hidden&&!paused&&!document.body.classList.contains('scene-full'));
  if(vision && preview3d) releasePreview();
  const report=cockpitPerceptionReport(frameWindow);
  if($('visionTools').textContent!=='視覺設定')$('visionTools').textContent='視覺設定';$('visionTools').dataset.attention=String(!report.camera||report.objects.enabled!==true||['load_error','inference_error','unsupported'].includes(report.objects.status));$('visionTools').title=report.summary;$('visionTools').setAttribute('aria-label',`視覺設定：${report.summary}`);$('advancedVisionTools').textContent=document.body.classList.contains('advanced-vision')?'收起進階影像工具':'進階影像工具';
  $('visionDiagnostic').textContent=report.summary;
  if($('trackDetails')?.open && $('visionSettings').open && performance.now()-reportAt>=500){
    reportAt=performance.now();$('trackReport').textContent=trackingReport(frameWindow?.CarrotVisionPerception?.tracking?.());
  }
  const cameraButton=frameWindow?.document.getElementById('btnStartVision');
  const visionState=frameWindow?.CarrotVisionState;
  const cameraProgress=visionState&&!['inactive','unavailable'].includes(visionState.phase)?[visionState.statusText,visionState.detailText].filter(Boolean).join(' · '):'';
  const modelSource=modelPerceptionSource(model,state.stamp('modelV2'),performance.now());
  $('visionCameraStatus').textContent=[report.camera?'已取得影像；辨識結果仍依下列模型狀態更新。':cameraButton?.disabled?(cameraButton.title||'車機尚未啟用 Carrot Vision，請至工具／診斷確認。'):cameraProgress||'本機 3D 使用車機感知資料；可在進階影像工具開啟前鏡頭。',modelSource].filter(Boolean).join(' ');
  $('objectDetectionStatus').textContent=report.objects.text+(report.objects.count?` · 模型回報 ${report.objects.count} 項，其中 ${report.objects.positioned} 項可定位`: '')+(report.objects.classes?`（${report.objects.classes}）`:'');
  $('roadDetectionStatus').textContent=report.road.text+(report.road.count?` · 模型回報 ${report.road.count} 項`: '');
  $('environmentDetectionStatus').textContent=report.environment.text;
  if(!savingVision){$('detectionEnvironment').checked=report.environment.enabled===true;$('detectionEnvironment').disabled=report.environment.enabled===null;$('detectionObjects').checked=report.objects.enabled===true;$('detectionRoad').checked=report.road.enabled===true;$('detectionObjects').disabled=report.objects.enabled===null;$('detectionRoad').disabled=report.road.enabled===null;}
  $('retryDetection').disabled=!report.objects.enabled&&!report.road.enabled&&!report.environment.enabled;
  $('openBev').textContent=frameWindow?.CarrotWebSettingsState?.vision_presentation==='bev'?'切回道路視角':'切換俯視視角';
  $('resetView').disabled=!frameWindow?.CarrotVisionView||frameWindow?.CarrotWebSettingsState?.vision_presentation==='bev';$('resetViewSetting').disabled=$('resetView').disabled;
  if(webVision&&!frameWindow?.CarrotVisionReplay?.isActive?.()&&frameWindow?.CarrotVisionReplay?.status?.()?.active!==true){
    const metric=frameWindow?.CarrotLiveRuntimeState?.runtime?.params?.IsMetric;
    const payload=cockpitHudPayload(state,metric==null?true:Boolean(Number(metric)),frameWindow?.CarrotHudDataBridge,intent);
    if(frameWindow){
      const frame=$('features').getBoundingClientRect();let obstruction=0;
      for(const node of [document.querySelector('.dock'),$('workspaceTitle'),$('ccDrive')]){const r=node?.getBoundingClientRect();
        if(r&&r.width&&r.height&&r.right>frame.left&&r.left<frame.right&&r.top>=frame.top+frame.height/2&&r.top<frame.bottom)obstruction=Math.max(obstruction,frame.bottom-r.top);
      }
      frameWindow.document.documentElement?.style?.setProperty('--cockpit-bottom-obstruction',`${Math.max(0,obstruction)}px`);
      // Parent instruments sit above the embedded Vision HUD. Reserve their
      // measured lower edge after font, viewport and panel changes.
      const instruments=$('visionInstruments').getBoundingClientRect();
      const noticeTop=instruments.width&&instruments.height?Math.max(0,instruments.bottom-frame.top+12):0;
      const frameStyle=frameWindow.document.documentElement?.style;
      const noticeValue=`${noticeTop}px`;
      if(frameStyle?.getPropertyValue('--cockpit-lane-notice-top')!==noticeValue)frameStyle?.setProperty('--cockpit-lane-notice-top',noticeValue);
      frameWindow.document.body.dataset.cockpitTelemetryFresh=String(Boolean(payload));
    }
    if(payload){frameWindow?.DriveVisionHudContent?.update?.(payload);hudHadData=true;}
    else if(hudHadData){frameWindow?.DriveVisionHudContent?.update?.({sourceStale:true,isMetric:metric==null?true:Boolean(Number(metric))});hudHadData=false;}
  }
  const speedValue = value => Number.isFinite(value) ? Math.round(value) : '—';
  $('speed').textContent = speedValue(webVision || previewVisible ? intent?.speedKph : t.speed);
  $('limit').textContent = speedValue(intent?.limitKph);
  $('setSpeed').textContent = speedValue(intent?.cruiseKph);
  $('visionSetSpeed').textContent = $('setSpeed').textContent;
  $('gear').textContent=({park:'P',reverse:'R',neutral:'N',drive:'D',sport:'S'})[t.gear]||'—';
  document.body.dataset.parked=String(t.parked);
  const now=performance.now(), car=state.get('carState'), stamp=state.stamp('carState');
  const validCar=car?.canValid===true && !car.canTimeout && !car._sourceInvalid && Number.isFinite(stamp) && now>=stamp && now-stamp<=500;
  const lights=vehicleLamps(car,!validCar,now,skin.id);
  updatePaintPreview(skin,skin.id==='sorento'?lights:{});
  const battery=tractionBatteryPercent(car,vehicleSkin.current(),stamp,now);
  if($('vehicleDetails').open){
    $('ccFactGear').textContent=validCar?$('gear').textContent:'—';
    $('ccFactSpeed').textContent=validCar&&Number.isFinite(intent?.speedKph)?Math.round(intent.speedKph)+' km/h':'—';
    $('ccFactPower').textContent=battery===null?'—':battery+'%';
  }
  accessories.update({car:validCar?car:null, skin, carStamp:stamp, batteryPercent:battery});
  $('tractionPercent').textContent = battery === null ? '—' : battery + '%';
  $('tractionBattery').dataset.available = String(battery !== null);
  const controlLabels=assistStates(t);
  const controlSignature=controlLabels.map(item=>item.state).join(':');
  for(const id of ['assist','visionAssist']){const node=$(id);if(node.dataset.controlSignature===controlSignature)continue;node.dataset.controlSignature=controlSignature;node.replaceChildren(...controlLabels.map(item=>{const span=document.createElement('span');span.className='assist-axis';span.dataset.state=item.state;span.textContent=`${item.axis}：${item.text}`;return span;}));node.setAttribute('aria-label',controlLabels.map(item=>`${item.axis}：${item.text}`).join('；'));}
  $('visionGear').textContent=$('gear').textContent;$('visionSpeed').textContent=$('speed').textContent;$('visionLimit').textContent=$('limit').textContent;$('compactSpeed').textContent=`${t.speed??'—'} km/h · ${$('gear').textContent}`;
  const connection = $('connection');
  const phase = t.gear ? 'connected' : transportPhase === 'connected' ? 'waiting' : transportPhase;
  const message = {connected:'車機已連線', waiting:'已連線 · 車況待更新', retrying:'正在重新連線', connecting:'正在連線'}[phase] || '正在連線';
  if (connection.textContent !== message || connection.dataset.state !== phase) {
    connection.dataset.state = phase;
    connection.textContent = message;
    connection.setAttribute('aria-label', message + '，查看連線狀態');
  }
  $('connectionSummary').textContent=transportPhase==='retrying'?'連線中斷，會保留目前裝置並自動重試。':t.gear?'車機資料持續更新。':transportPhase==='connecting'?'正在建立車機資料通道。':'通道已連接，等待車機提供新鮮車況。';$('connectionAttempts').textContent=String(failures);$('connectionReason').textContent=({'connect-timeout':'連線建立逾時','heartbeat-timeout':'通道無回應','network-error':'網路連線中斷','socket-closed':'通道已關閉','format-error':'資料格式不符，請更新車機','connect-failed':'無法建立資料通道'})[transportReason]||'—';$('driveStatusPill').textContent=t.latActive===null||t.longActive===null?'等待控制狀態':t.latActive&&t.longActive?'輔助駕駛介入中':t.latActive?'橫向控制介入中':t.longActive?'縱向控制介入中':'輔助駕駛未介入';$('driveStatusPill').dataset.active=String(t.latActive===true||t.longActive===true);document.querySelectorAll('[data-gear]').forEach(node=>node.classList.toggle('active',node.dataset.gear===t.gear));$('alert').textContent=t.alert;$('alert').hidden=!t.alert;
  $('sceneStatus').textContent=t.parked?'停車車況・依有效前方觀測顯示':model?'模型／雷達觀測視覺・非環景實景':'模型資料尚未更新';
  $('lead').textContent=radar?.leadOne?.status&&Number.isFinite(radar.leadOne.dRel)?`前車 ${radar.leadOne.dRel.toFixed(1)} m`:'前車 —';
  const ds=state.get('deviceState'),temps=ds?.cpuTempC?.filter(Number.isFinite)||[];$('temperatures').textContent=temps.length?`車機 ${Math.round(Math.max(...temps))}°C`:'車機 —';$('storage').textContent=Number.isFinite(ds?.freeSpacePercent)?`可用空間 ${Math.round(ds.freeSpacePercent)}%`:'空間 —';
  tireLabels(validCar?car:null).forEach((v,i)=>{$(['tireFl','tireFr','tireRl','tireRr'][i]).textContent=v;});
  const route=navigationView()?.snapshot();$('routeName').textContent=route?.busy?'正在更新導航…':!route?.known?route?.error?'導航狀態無法確認，請開啟導航重試。':'正在讀取目前導航…':route.active?route.label:'尚未設定目的地';$('routeEnd').disabled=!route?.known||!route.active||route.busy;
  if(pendingMode!==null&&!t.parked){cancelMode();$('profileStatus').textContent='車況已變更，已取消待確認的模式；未送出設定。';}
  if(document.body.dataset.consoleHome==='true')updateConsole(route);
  const hasRoute=String(layoutChoice.value!=='single'&&Boolean(route?.known && (route.active || route.mapReady)));
  if(document.body.dataset.hasRoute!==hasRoute){
    document.body.dataset.hasRoute=hasRoute;
  }
  applyAppearance();
  if(!kiaCluster)kiaRenderer.pause();
  if(kiaCluster){
    $('kiaSpeed').textContent=speedValue(intent?.speedKph);
    $('kiaCruise').textContent=speedValue(intent?.cruiseKph);
    $('kiaLimit').textContent=speedValue(intent?.limitKph);
    $('kiaGear').textContent=validCar?$('gear').textContent:'—';
    const stamps={carState:stamp,modelV2:state.stamp('modelV2'),radarState:state.stamp('radarState')};
    const traffic=cockpitTraffic(model,radar,stamps,now,[],car,intent?.corners,intent?.sceneObjects ?? null,drivingIntent.signals().signalHeads,intent?.headings,intent?.standingRadar);
    const freshModel=!model?._sourceInvalid && Number.isFinite(stamps.modelV2) && now>=stamps.modelV2 && now-stamps.modelV2<=500;
    const night=document.body.classList.contains('night');
    const road=freshModel?model:null;
    const liveCar=validCar?car:null;
    const steer=liveCar&&skin.id==='sorento'
      ? cockpitHudPayload(state,true,frameWindow?.CarrotHudDataBridge,intent)?.measuredRoadWheelDeg : null;
    kiaRenderer.render(frameWindow,traffic,road,liveCar,skin,lights,night,
      frameWindow&&!replaying(frameWindow)?stamp:null,signalIndicators(drivingIntent.signals()),steer,intent?.light);
  }
  const c=$('scene'),r=previewBounds;
  if(!r.width||!r.height||visibleCore()==='vision'){vehicleParking.update(false);preview3d?.pause();return;}
  const scale=Math.min(devicePixelRatio||1,1.5),w=Math.max(1,Math.round(r.width*scale)),h=Math.max(1,Math.round(r.height*scale));if(c.width!==w||c.height!==h){c.width=w;c.height=h;}ctx.setTransform(scale,0,0,scale,0,0);
  const at=performance.now();
  const cue=intentText(intent,false);
  $('sceneTurn').hidden=!cue;
  $('sceneTurn').textContent=cue;
  const parkingAssist=coreWindow()?.CarrotWebSettingsState?.vision_parking_assist===true;
  const preview={model:t.parked&&!parkingAssist?null:model,radar,tracks:parkVehicles(steadyTracks(cockpitTraffic(model,radar,{modelV2:state.stamp('modelV2'),radarState:state.stamp('radarState'),carState:state.stamp('carState')},at,[],car,intent?.corners,intent?.sceneObjects ?? null,drivingIntent.signals().signalHeads,intent?.headings,intent?.standingRadar),at),parkingAssist?[]:drivingIntent.spaces())};
  const camera=t.parked&&parkingAssist?{...PARKING_VIEW}:null,night=document.body.classList.contains('night');
  vehicleParking.update(!!camera&&coreWindow()?.__CARROT_BOOTSTRAP__?.vehicleParkingScene===true&&!document.hidden&&!paused);
  const observed=vehicleParking.sample();
  if(camera){
    preview.parkingCue=parkingObservation(preview);
    combineParking(preview,observed);
    camera.parkingPoints=preview.parking?.flatMap(slot=>slot.corners);
    if(observed)$('sceneStatus').textContent='停車俯視 · 車機 USB eGPU 模型'+(preview.parkingCue?' · 距前鏡頭約 '+Math.round(preview.parkingCue.distance)+' m':'')+(observed.slots.length?' · 影像覆核車格 '+observed.slots.length:'');
  }
  const lamps=lights;
  const factory=coreWindow()?.CarrotCreateDrivingScene3D;
  if(previewOwner!==factory){releasePreview();if(factory){
    previewOwner=factory;preview3d=factory(document,coreWindow(),{localScene:true});$('scene-surface').appendChild(preview3d.canvas);
  }}
  preview.signals=signalIndicators(drivingIntent.signals());
  preview.spaces=drivingIntent.spaces();
  preview.displayPath=previewPath(camera?null:preview.model);
  const tunnel=previewTunnel(intent?.light,car?.vEgo,at);preview.tunnel=camera?null:tunnel;
  const rearPoints=rearFraming(preview.tracks,at);
  const previewCamera=camera||(rearPoints.length?{roadOverview:true,rearPoints}:null);
  const rendered=!!preview3d?.render(w,h,preview,{night,rainbow:drivingIntent.rainbow(),view:previewCamera,skin,lamps});
  c.hidden=rendered;
  if(!rendered)drawDrivingScene(ctx,r.width,r.height,preview,{camera:previewCamera,night,drawEgo:(context,project)=>drawCockpitVehicle(context,project,{skin,lamps}),text:(k,f)=>({scene_kind_person:'行人',scene_kind_motorcycle:'機車',scene_kind_bicycle:'自行車',scene_kind_bus:'公車',scene_kind_truck:'貨車'})[k]||f});
  if(camera)vehicleParking.drawn(observed,preview);
  // The data comes ten times a second, twice as many pictures make a vehicle fade smoothly
  if(fadeTimer===null&&fading(preview.tracks))fadeTimer=setTimeout(()=>{fadeTimer=null;render();},50);
}
async function modeRead(){try{const r=await fetch('/api/params_bulk?names=MyDrivingMode,MyDrivingModeAuto',{cache:'no-store'});if(!r.ok)throw Error();const d=await r.json();currentMode=Number(d.values?.MyDrivingMode);document.querySelectorAll('[data-mode]').forEach(b=>b.classList.toggle('current',Number(b.dataset.mode)===currentMode));$('profileStatus').textContent=Number(d.values?.MyDrivingModeAuto)>0?'自動駕駛模式目前開啟，實際模式可能依路況切換。':'選擇後會先確認；此處只在停車 P 檔開放修改。';}catch{$('profileStatus').textContent='無法讀取模式，請確認車機連線。';currentMode=null;}}
let pendingMode=null;
function cancelMode(){pendingMode=null;$('modeConfirm').hidden=true;}
$('modeCancel').onclick=cancelMode;$('profiles').addEventListener('close',cancelMode);
$('profile').onclick=()=>{cancelMode();$('profiles').showModal();void modeRead();};
document.querySelectorAll('[data-mode]').forEach(b=>b.onclick=()=>{
  if(busy)return;cancelMode();const mode=Number(b.dataset.mode);
  if(!telemetry(state).parked){$('profileStatus').textContent='請在 P 檔、靜止且駕駛輔助未啟用時修改。';return;}
  if(!MODES[mode])return;pendingMode=mode;$('modeQuestion').textContent=`將 Carrot 駕駛模式改為「${MODES[mode]}」？`;$('modeConfirm').hidden=false;
});
$('modeApply').onclick=async()=>{
  const mode=pendingMode;if(busy||!MODES[mode])return;cancelMode();
  if(!telemetry(state).parked){$('profileStatus').textContent='車況已變更，未送出設定。';return;}
  busy=true;document.querySelectorAll('[data-mode]').forEach(x=>x.disabled=true);
  try{const r=await fetch('/api/param_set',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:'MyDrivingMode',value:mode,source:'cockpit'})});if(!r.ok)throw Error();await modeRead();$('profileStatus').textContent=currentMode===mode?`已確認儲存：${MODES[mode]}`:'設定結果不一致，請到控制與設定確認。';}
  catch{$('profileStatus').textContent='結果未確認；不會自動重送，請到控制與設定查看。';}finally{busy=false;document.querySelectorAll('[data-mode]').forEach(x=>x.disabled=false);}
};
window.CarrotCockpit={layoutVersion,back(){const dialog=document.activeElement?.closest?.('dialog[open]') || document.querySelector('dialog[open]');if(dialog){dialog.close();return true;}if(panes().map&&nav.contentDocument?.body.classList.contains('search-open')){if(!navKeys?.back())closeNavigationSearch(true);return true;}if(view!=='navigation'&&closeEmbeddedDialog(coreWindow()))return true;if(view==='setting'&&backInSettings(coreWindow()))return true;if(view==='vision'&&document.body.classList.contains('advanced-vision')){advancedVision(false);return true;}if(!['vision','navigation'].includes(view)){panel(primary);return true;}if(liveEntry!==null){cancelLiveEntry();return true;}if(document.body.dataset.liveFull==='true'){setLiveFull(false);return true;}if(livePanel.active()){exitLive();return true;}if(expanded){restoreHome();return true;}return false;},pause(){if(paused)return;cancelLiveEntry();livePanel.select(false);paused=true;updateCamera('');syncPanes();rest();kiaRenderer.suspend();selectCore('setting');},resume(){paused=false;syncPanes();selectCore(visibleCore());resumeDisplay();}};
const vehicleParking=vehicleParkingSource(window);
const updateClock=()=>{$('clock').textContent=cockpitClock();};updateClock();setInterval(updateClock,1000);document.addEventListener('visibilitychange',updateClock);
panel(view);connect();setInterval(()=>{if(!paused)render();},100);render();
