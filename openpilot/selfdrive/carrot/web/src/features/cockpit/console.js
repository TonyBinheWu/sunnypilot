import {drawShowroom,showroomRevision} from './showroom.js';
import {inspectorCamera} from './vehicle_inspector.js';
import {drawCockpitVehicle} from './vehicle.js';

export {PANORAMA_MEDIA as CONSOLE_MEDIA} from './panorama.js';

export function consoleGesture(dx,dy,area) {
  if (Math.abs(dx)>Math.max(65,Math.abs(dy)*1.5)) {
    if (area==='home' && dx<0) return 'apps';
    if (area==='apps' && dx>0) return 'close';
  }
  if (Math.abs(dy)>Math.max(45,Math.abs(dx)*1.5)) {
    if (area==='top' && dy>0) return 'quick';
    if (area==='quick' && dy<0) return 'close';
  }
  return null;
}

// Gestures belong to the surrounding chrome, never to the route or scene canvases.
function listen(node,area,handle) {
  let start=null;
  node.addEventListener('pointerdown',e=>{
    if (node.dataset.parkView==='park'||node.dataset.parkView==='transition')return;
    if (!e.isPrimary || e.button!==0 || e.target.closest('input,select,textarea,canvas:not(#kiaRoad):not(#ccCar)')) return;
    start={x:e.clientX,y:e.clientY,id:e.pointerId};
    e.target.setPointerCapture?.(e.pointerId);
  });
  node.addEventListener('pointercancel',()=>{start=null;});
  node.addEventListener('pointerup',e=>{
    if (e.pointerId!==start?.id) return;
    const action=consoleGesture(e.clientX-start.x,e.clientY-start.y,area);
    start=null;
    if (!action) return;
    const swallow=ev=>{ev.preventDefault();ev.stopImmediatePropagation();};
    node.addEventListener('click',swallow,{once:true,capture:true});
    setTimeout(()=>node.removeEventListener('click',swallow,true),350);
    handle(action);
  });
}

export function installConsole(doc,{focus,home,quick}) {
  const get=id=>doc.getElementById(id);
  const apps=get('apps'), controls=get('ccQuick'), vehicle=get('ccCar');
  const showApps=()=>get('appsButton').click();
  get('ccMenu').onclick=get('ccPages').onclick=showApps;
  get('ccHome').onclick=get('ccRestore').onclick=home;
  get('ccDrive').onclick=()=>focus('vision');
  get('ccMap').onclick=()=>focus('navigation');
  get('ccVehicle').onclick=()=>get('vehicleDock').click();
  function openQuick(){
    quick('sync');
    controls.showModal();
  }
  get('ccPull').onclick=openQuick;
  get('ccQuickShortcut').onclick=()=>{apps.close();openQuick();};
  // Keep one audio element, playlist and object URL when moving between the card and player.
  const player=get('ccPlayer'), slot=get('ccPlayerSlot');
  const media=doc.querySelector('#accessoryContent [data-content="media"]');
  const origin=media?.parentElement;
  let wasHidden=false;
  get('ccMediaShortcut').onclick=()=>{
    apps.close();
    if(!origin){get('panoramaMusic')?.click();return;}
    wasHidden=media.hidden;
    slot.append(media);media.hidden=false;
    player.showModal();
  };
  player.addEventListener('close',()=>{
    if(!origin)return;
    origin.append(media);media.hidden=wasHidden;
  });
  const lights=get('ccLights');
  get('ccLampsShortcut').onclick=event=>{
    event.preventDefault();apps.close();
    const frame=lights.querySelector('iframe');
    frame.src=get('ccLampsShortcut').href;
    lights.showModal();
  };
  lights.addEventListener('close',()=>lights.querySelector('iframe').removeAttribute('src'));
  get('ccDeviceShortcut').onclick=event=>{
    event.preventDefault();apps.close();
    get('ccDeviceState').textContent=get('connection').textContent;
    get('ccDevice').showModal();
  };
  get('ccInspectConnection').onclick=()=>{get('ccDevice').close();get('connection').click();};
  for (const button of doc.querySelectorAll('[data-quick]')) button.onclick=()=>{
    controls.close();
    quick(button.dataset.quick);
  };
  listen(get('ccPull'),'top',openQuick);
  listen(get('ccPages'),'home',showApps);
  listen(get('ccVehicle'),'home',showApps);
  listen(get('kiaCluster'),'home',showApps);
  listen(get('visionInstruments'),'home',showApps);
  listen(get('panoramaCards'),'home',showApps);
  listen(get('ccMap'),'home',showApps);
  listen(apps,'apps',()=>{apps.close();if(doc.body.dataset.consoleHome!=='true')home();});
  listen(controls,'quick',()=>controls.close());
  let last='';
  const label=(id,value)=>{if(get(id).textContent!==value)get(id).textContent=value;};
  return ({skin,route,lamps,battery})=>{
    label('ccRoute',route?.busy?'正在更新導航…':route?.known&&route.active?route.label||'導航中':route?.error?'導航狀態無法確認':'展開地圖');
    if (!vehicle.clientWidth || !vehicle.clientHeight) return;
    label('ccName',skin.name);
    label('ccPower',battery===null?'車況與胎壓':'電量  '+battery+'%');
    const scale=Math.min(Math.max(doc.defaultView.devicePixelRatio||1,1.75),2);
    const w=Math.round(vehicle.clientWidth*scale),h=Math.round(vehicle.clientHeight*scale);
    const key=JSON.stringify([w,h,skin.id,skin.paint,skin.finish,showroomRevision(),lamps]);
    if(last===key)return;
    const ctx=vehicle.getContext('2d');
    if(!ctx)return;
    last=key;
    vehicle.width=w;vehicle.height=h;
    const project=inspectorCamera(w,h,.98,.21);
    if(!drawShowroom(ctx,project,skin,lamps))drawCockpitVehicle(ctx,project,{skin,lamps});
  };
}
