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
    if (!e.isPrimary || e.target.closest('.kia-drive-zoom')){start=null;return;}
    if (node.dataset.parkView==='park'||node.dataset.parkView==='transition')return;
    if (e.button!==0 || e.target.closest('input,select,textarea,canvas:not(#kiaRoad)')) return;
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
  const apps=get('apps'), controls=get('ccQuick');
  const showApps=()=>get('appsButton').click();
  get('ccMenu').onclick=get('ccPages').onclick=showApps;
  get('ccHome').onclick=get('ccRestore').onclick=get('ccShrink').onclick=home;
  get('ccDrive').onclick=()=>focus('vision');
  get('ccMap').onclick=()=>focus('navigation');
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
  listen(get('kiaCluster'),'home',showApps);
  listen(get('visionInstruments'),'home',showApps);
  listen(get('ccMap'),'home',showApps);
  listen(apps,'apps',()=>{apps.close();if(doc.body.dataset.consoleHome!=='true')home();});
  listen(controls,'quick',()=>controls.close());
  const routeLabel=get('ccRoute');
  return route=>{
    const label=route?.busy?'正在更新導航…':route?.known&&route.active?route.label||'導航中':route?.error?'導航狀態無法確認':'';
    if(routeLabel.textContent!==label)routeLabel.textContent=label;
  };
}
