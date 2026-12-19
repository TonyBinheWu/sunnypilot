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
// The closed sheet previews without opening a modal or stealing the pointer.
export function sheetOffset(dx,dy,area,width) {
  if (Math.abs(dx)<8 || Math.abs(dx)<=Math.abs(dy)*1.5) return null;
  if (area==='home' && dx<0) return Math.max(0,width+dx);
  if (area==='apps' && dx>0) return Math.min(width,dx);
  return null;
}

export function listenConsoleGesture(node,area,handle,sheet) {
  let start=null;
  function reset(){
    if (start?.dragging) {
      delete sheet.dataset.sliding;
      sheet.style.removeProperty('transform');
    }
    start=null;
  }
  node.addEventListener('pointerdown',e=>{
    reset();
    if (!e.isPrimary || e.target.closest('.kia-drive-zoom')){start=null;return;}
    if (node.dataset.parkView==='park'||node.dataset.parkView==='transition')return;
    if (e.button!==0 || e.target.closest('input,select,textarea,canvas:not(#kiaRoad)')) return;
    start={x:e.clientX,y:e.clientY,id:e.pointerId,width:sheet?.ownerDocument?.documentElement.clientWidth};
    e.target.setPointerCapture?.(e.pointerId);
  });
  node.addEventListener('pointermove',e=>{
    if (!sheet || e.pointerId!==start?.id) return;
    if (node.dataset.parkView==='park' || node.dataset.parkView==='transition') {reset();return;}
    const x=sheetOffset(e.clientX-start.x,e.clientY-start.y,area,start.width);
    if (x===null) {
      if (start.dragging) reset();
      return;
    }
    if (!start.dragging) {
      start.dragging=true;
      sheet.dataset.sliding=area;
      // On short head units the dialog is centered, leaving a gutter.
      // Measure it once so even the first few pixels of a drag are visible.
      if (area==='home') {
        sheet.scrollTop=0;
        start.inset=sheet.getBoundingClientRect().left;
      }
    }
    sheet.style.transform='translate3d('+Math.max(0,x-(start.inset||0))+'px,0,0)';
  },{passive:true});
  for(const type of ['lostpointercapture','pointercancel'])node.addEventListener(type,e=>{
    if (e.pointerId===start?.id) reset();
  });
  node.addEventListener('pointerup',e=>{
    if (e.pointerId!==start?.id) return;
    const action=consoleGesture(e.clientX-start.x,e.clientY-start.y,area);
    const from=start.dragging && sheet.style.transform;
    reset();
    if (!action) return;
    if (from && area==='home') {
      sheet.dataset.paged='true';
      sheet.addEventListener('close',()=>{delete sheet.dataset.paged;},{once:true});
    }
    const swallow=ev=>{ev.preventDefault();ev.stopImmediatePropagation();};
    node.addEventListener('click',swallow,{once:true,capture:true});
    setTimeout(()=>node.removeEventListener('click',swallow,true),350);
    handle(action);
    if (from && area==='home' && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
      sheet.animate?.([{transform:from},{transform:'translate3d(0,0,0)'}],{duration:115,easing:'ease-out'});
    }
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
  listenConsoleGesture(get('ccPull'),'top',openQuick);
  for(const id of ['ccPages','kiaCluster','visionInstruments','ccMap']) listenConsoleGesture(get(id),'home',showApps,apps);
  listenConsoleGesture(apps,'apps',()=>{apps.close();if(doc.body.dataset.consoleHome!=='true')home();},apps);
  listenConsoleGesture(controls,'quick',()=>controls.close());
  const routeLabel=get('ccRoute');
  return route=>{
    const label=route?.busy?'正在更新導航…':route?.known&&route.active?route.label||'導航中':route?.error?'導航狀態無法確認':'';
    if(routeLabel.textContent!==label)routeLabel.textContent=label;
  };
}
