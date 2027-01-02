import {drawShowroom,showroomModels} from './showroom.js';
import {wrapText} from './wrap.js';
import {drawCockpitVehicle, VEHICLE_SKINS} from './vehicle.js';
import {vehicleLamps} from './vehicle_lamps.js';

const parts = {hatch:'後車廂', glass:'車窗', charge:'充電蓋'};
const initialBearing = 2.6;

export function inspectorCamera(width, height, bearing, elevation) {
  const scale = Math.min(width / 5.55, height / 3.65);
  const c = Math.cos(bearing), s = Math.sin(bearing);
  const cosE = Math.cos(elevation), sinE = Math.sin(elevation);
  const project = (x, y, z) => [
    width / 2 + scale * (-s*x + c*y),
    height * .55 - scale * ((z - .65)*cosE - (x*c + y*s)*sinE),
  ];
  project.view = [c*cosE, s*cosE, sinE];
  return project;
}

export function createVehicleInspector(mount) {
  const doc = mount.ownerDocument, win = doc.defaultView, dialog = mount.closest('dialog');
  mount.innerHTML = `<header><strong data-model-name>本車</strong><small>車身示意</small></header>
    <div class="inspector-stage"><canvas tabindex="0" aria-label="車身模型，拖曳或用方向鍵旋轉"></canvas><div class="inspector-points"></div></div>
    <div class="inspector-parts" aria-label="車身部位"></div><p class="inspector-status" role="status" hidden></p>`;
  const canvas = mount.querySelector('canvas'), ctx = canvas.getContext('2d');
  const label = mount.querySelector('[data-model-name]'), feedback = mount.querySelector('.inspector-status');
  const hotspots = new Map(), options = new Map();
  let skin = VEHICLE_SKINS.generic, bearing = initialBearing, elevation = .34;
  let lamps = {}, signature = '', pointer = null, dragX = 0, dragY = 0, requested = 0, selection = null;
  function inspect(part) {
    selection = part;
    feedback.hidden = false;
    feedback.textContent = parts[part] + ' · 車機未提供開閉狀態或遠端操作';
    for (const [key, button] of options) button.setAttribute('aria-pressed', String(key === part));
    for (const [key, button] of hotspots) button.classList.toggle('selected', key === part);
  }
  for (const [key, name] of Object.entries(parts)) {
    const point = doc.createElement('button'), option = doc.createElement('button');
    point.type = option.type = 'button';
    point.className = 'inspector-hotspot';
    point.setAttribute('aria-label', '查看' + name);
    point.title = name;
    option.textContent = name;
    option.setAttribute('aria-pressed','false');
    point.onclick = option.onclick = () => inspect(key);
    mount.querySelector('.inspector-points').append(point);
    mount.querySelector('.inspector-parts').append(option);
    hotspots.set(key,point); options.set(key,option);
  }
  function draw() {
    requested = 0;
    if (!ctx || !dialog?.open || doc.hidden) return;
    const {width, height} = canvas.getBoundingClientRect();
    if (!width || !height) return;
    const ratio = Math.min(win.devicePixelRatio || 1, 2);
    const w = Math.round(width*ratio), h = Math.round(height*ratio);
    if (canvas.width !== w || canvas.height !== h) {canvas.width=w; canvas.height=h;}
    ctx.setTransform(w/width,0,0,h/height,0,0);
    ctx.clearRect(0,0,width,height);
    const project = inspectorCamera(width,height,bearing,elevation);
    const detailed=drawShowroom(ctx,project,skin,lamps);
    if(!detailed)drawCockpitVehicle(ctx,project,{skin,lamps});
    const credit=mount.querySelector('header small');
    if(credit)credit.textContent=detailed?showroomModels[skin.id]:'車身示意';
    const [a,b] = project.view;
    const anchors = {
      hatch: {pos:[-2.05,0,.86], visible:a<-.22},
      glass: {pos:[.13,Math.sign(b)*.80,1.12], visible:Math.abs(b)>.28},
      charge:{pos:[-1.65,.81,.77], visible:skin.id==='ev6' && b>.35 && a<.32},
    };
    for (const [key, node] of hotspots) {
      const {pos, visible} = anchors[key];
      node.hidden = !visible;
      if (!visible) continue;
      const [x,y] = project(...pos.map((v,i)=>v*skin.scale[i]));
      node.style.left = x+'px'; node.style.top = y+'px';
    }
  }
  function schedule() {
    if (!requested && dialog?.open && !doc.hidden) requested = win.requestAnimationFrame(draw);
  }
  function rotate(dx,dy) {
    bearing = (bearing + dx + 2*Math.PI) % (2*Math.PI);
    elevation = Math.min(1.03, Math.max(.10, elevation + dy));
    schedule();
  }
  canvas.addEventListener('pointerdown', e => {
    if (pointer !== null || e.button !== 0) return;
    pointer=e.pointerId; dragX=e.clientX; dragY=e.clientY;
    canvas.setPointerCapture(pointer);
  });
  canvas.addEventListener('pointermove', e => {
    if (pointer !== e.pointerId) return;
    rotate((dragX-e.clientX)*.013, (e.clientY-dragY)*.008);
    dragX=e.clientX; dragY=e.clientY;
  });
  canvas.addEventListener('lostpointercapture', () => {pointer=null;});
  canvas.addEventListener('keydown', e => {
    const offset = {ArrowLeft:[.2,0],ArrowRight:[-.2,0],ArrowUp:[0,.1],ArrowDown:[0,-.1]}[e.key];
    if (!offset) return;
    e.preventDefault(); rotate(...offset);
  });
  const resize = new win.ResizeObserver(schedule);
  resize.observe(canvas);
  const observer = new win.MutationObserver(schedule);
  if (dialog) observer.observe(dialog,{attributes:true,attributeFilter:['open']});
  doc.addEventListener('visibilitychange', schedule);
  doc.addEventListener('carrot:showroomready',schedule);
  return {
    update(next, car, stamp) {
      if (!next?.scale) return;
      const nextLamps=vehicleLamps(car,!car,Number.isFinite(stamp)?stamp:0,next.id);
      const key=[next.id,next.name,next.paint,next.finish,next.livery,next.wrap&&wrapText(next.wrap),JSON.stringify(nextLamps)].join('/');
      if (key===signature) return;
      signature=key; skin=next; lamps=nextLamps;
      label.textContent=next.name;
      options.get('charge').hidden=next.id!=='ev6';
      if (selection==='charge' && next.id!=='ev6') {selection=null;feedback.hidden=true;options.get('charge').setAttribute('aria-pressed','false');hotspots.get('charge').classList.remove('selected');}
      schedule();
    },
    dispose() {
      resize.disconnect(); observer.disconnect();
      doc.removeEventListener('visibilitychange',schedule);
      doc.removeEventListener('carrot:showroomready',schedule);
      win.cancelAnimationFrame(requested);
    }
  };
}
