import { createParkedCar } from "./parked-car.js";

const HOME = {yaw:-0.65, pitch:0.25};
const REAR = {yaw:Math.PI, pitch:0.22};
const TAU = 2*Math.PI;
const wrap = n => Math.atan2(Math.sin(n), Math.cos(n));
const limitPitch = n => Math.max(0.05, Math.min(1.24,n));
const IDLE_MS = 6000;

export function createParkingView(canvas) {
  let pose = {...HOME}, mode = null, theme = "light", lamps = {};
  let gesture = null, idle = 0, frame = 0, transition = null, dirty = true, destroyed = false;
  let renderer = null, pageHidden = false;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");

  function draw(now) {
    frame = 0;
    if (destroyed || document.hidden || pageHidden) return;
    if (transition) {
      const {from,to,start} = transition;
      const t = Math.min(1, Math.max(0,(now-start)/620));
      const eased = t*t*(3-2*t);
      pose = {yaw:wrap(from.yaw + wrap(to.yaw-from.yaw)*eased), pitch:from.pitch+(to.pitch-from.pitch)*eased};
      if (t === 1) transition = null;
      dirty = true;
    }
    if (dirty) {
      dirty = false;
      renderer?.draw({...pose,theme,lamps});
    }
    if (transition) invalidate();
  }
  function invalidate() {
    dirty = true;
    if (!frame && !destroyed && !document.hidden && !pageHidden) frame = requestAnimationFrame(draw);
  }
  function stopIdle() { clearTimeout(idle); idle = 0; }
  function moveTo(target) {
    stopIdle();
    if (reduced.matches || document.hidden || (Math.abs(wrap(target.yaw-pose.yaw))<.001 && Math.abs(target.pitch-pose.pitch)<.001)) {
      pose = {...target}; transition = null;
    } else {
      transition = {from:{...pose},to:target,start:performance.now()};
    }
    invalidate();
  }
  function scheduleHome() {
    stopIdle();
    if (mode === "park" && !gesture && !document.hidden) {
      idle = setTimeout(() => moveTo(HOME), IDLE_MS);
    }
  }
  function endGesture() {
    if (!gesture) return;
    const id = gesture.id;
    gesture = null;
    if (canvas.hasPointerCapture(id)) canvas.releasePointerCapture(id);
    scheduleHome();
  }
  function onDown(e) {
    if (mode !== "park" || gesture || e.button !== 0 || !e.isPrimary) return;
    const r = canvas.getBoundingClientRect();
    if (!r.width || !r.height) return;
    stopIdle(); transition = null;
    gesture = {id:e.pointerId,x:e.clientX,y:e.clientY,pose:{...pose},width:r.width,height:r.height};
    canvas.setPointerCapture(e.pointerId);
    canvas.focus({preventScroll:true});
  }
  function onMove(e) {
    if (gesture?.id !== e.pointerId) return;
    const dx=e.clientX-gesture.x, dy=e.clientY-gesture.y;
    pose = {yaw:wrap(gesture.pose.yaw + dx/gesture.width*TAU), pitch:limitPitch(gesture.pose.pitch-dy/gesture.height*1.9)};
    invalidate();
  }
  function onEnd(e) { if (gesture?.id === e.pointerId) endGesture(); }
  function onKey(e) {
    if (mode !== "park" || !["Home","ArrowLeft","ArrowRight","ArrowUp","ArrowDown"].includes(e.key)) return;
    e.preventDefault(); transition = null;
    if (e.key === "Home") { moveTo(HOME); return; }
    if (e.key === "ArrowLeft") pose.yaw = wrap(pose.yaw-0.19);
    if (e.key === "ArrowRight") pose.yaw = wrap(pose.yaw+0.19);
    if (e.key === "ArrowUp") pose.pitch = limitPitch(pose.pitch+0.1);
    if (e.key === "ArrowDown") pose.pitch = limitPitch(pose.pitch-0.1);
    invalidate(); scheduleHome();
  }
  function visibility() {
    if (destroyed) return;
    if (document.hidden || pageHidden) {
      endGesture(); stopIdle(); cancelAnimationFrame(frame); frame = 0;
      transition = null; pose = {...(mode === "park" ? HOME : REAR)};
      renderer?.destroy(); renderer = null;
      return;
    }
    if (!renderer) {
      renderer = createParkedCar(canvas,{onError:() => {
        canvas.setAttribute("aria-label","3D 車輛畫面無法載入");
      }});
      renderer.draw({...pose,theme,lamps});
    }
    invalidate();
  }
  const listeners = new AbortController(), opts = {signal:listeners.signal};
  canvas.addEventListener("pointerdown",onDown,opts); canvas.addEventListener("pointermove",onMove,opts);
  for (const event of ["pointerup","pointercancel","lostpointercapture"]) canvas.addEventListener(event,onEnd,opts);
  canvas.addEventListener("keydown",onKey,opts);
  window.addEventListener("blur",endGesture,opts); document.addEventListener("visibilitychange",visibility,opts);
  window.addEventListener("pagehide",()=>{ pageHidden=true; visibility(); },opts);
  window.addEventListener("pageshow",()=>{ pageHidden=false; visibility(); },opts);
  const resize = new ResizeObserver(invalidate);
  resize.observe(canvas);
  visibility();
  return {
    setTheme(value) { if (theme !== value) { theme = value; invalidate(); } },
    setLamps(value) {
      if (Object.keys(value).some(key => lamps[key] !== value[key])) { lamps = value; invalidate(); }
    },
    setMode(value) {
      if (mode === value) return;
      mode = value; endGesture(); moveTo(mode === "park" ? HOME : REAR);
      canvas.dataset.mode = mode;
      canvas.tabIndex = mode === "park" ? 0 : -1;
      canvas.setAttribute("aria-label",mode === "park" ? "車輛環視，可拖曳或用方向鍵旋轉，Home 回到斜前方" : "車身與同步燈號");
    },
    preset(side) {
      if (mode !== "park") return;
      endGesture(); moveTo(side === "rear" ? {yaw:-2.48,pitch:.28} : HOME);
      if (side === "rear") scheduleHome();
    },
    relocated() { endGesture(); invalidate(); },
    destroy() {
      destroyed = true; listeners.abort(); endGesture(); stopIdle(); cancelAnimationFrame(frame); resize.disconnect(); renderer?.destroy();
    },
  };
}
