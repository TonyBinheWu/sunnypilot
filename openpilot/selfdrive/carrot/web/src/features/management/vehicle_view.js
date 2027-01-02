// The cockpit app's own showroom model, camera, paint and trim, drawn on the simplified home.
import { drawShowroom, paintOptions, showroomModels } from "../cockpit/showroom.js";
import { drawCockpitVehicle, resolveVehicleSkin, selectedSkin } from "../cockpit/vehicle.js";
import { inspectorCamera } from "../cockpit/vehicle_inspector.js";
import { paintedVehicle } from "../cockpit/vehicle_paint.js";
import { readWrap, SETTING } from "../cockpit/wrap.js";

const BEARING = .96, ELEVATION = .22; // same view as the cockpit overview
const MODEL_WAIT_MS = 9000;           // the showroom request itself gives up after 8 s

const wrapped = text => { const wrap = readWrap(text); return wrap ? { wrap } : {}; };

/** The vehicle as the cockpit app shows it, including a model or colour chosen there. */
export function homeVehicle(values, setting = () => undefined, stored = () => null) {
  const skin = paintedVehicle(selectedSkin(resolveVehicleSkin(values), setting("vision_vehicle_model")), setting("vision_vehicle_color"));
  return { ...skin, ...paintOptions(stored("carrot_showroom_finish"), stored("carrot_showroom_livery")), ...wrapped(setting(SETTING)) };
}

export function createVehicleView(canvas, credit) {
  const doc = canvas.ownerDocument, win = doc.defaultView;
  let skin = null, bearing = BEARING, frame = 0, timer = 0, fallback = false, pointer = null, lastX = 0;

  function draw() {
    frame = 0;
    const width = canvas.clientWidth, height = canvas.clientHeight, context = canvas.getContext("2d");
    if (!skin || !context || !width || !height || doc.hidden) return;
    const ratio = Math.min(win.devicePixelRatio || 1, 2), w = Math.round(width * ratio), h = Math.round(height * ratio);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    context.clearRect(0, 0, w, h);
    const camera = inspectorCamera(w, h, bearing, ELEVATION);
    const detailed = drawShowroom(context, camera, skin);
    // Vehicles without a showroom model use the app's simplified body. Others wait for theirs.
    if (!detailed && (fallback || !Object.hasOwn(showroomModels, skin.id))) drawCockpitVehicle(context, camera, { skin });
    credit.textContent = detailed ? showroomModels[skin.id] : "";
  }
  const schedule = () => { frame ||= win.requestAnimationFrame(draw); };
  function rotate(delta) {
    bearing = (bearing + delta + 2 * Math.PI) % (2 * Math.PI);
    schedule();
  }
  canvas.addEventListener("pointerdown", event => {
    if (pointer !== null || event.button !== 0) return;
    pointer = event.pointerId;
    lastX = event.clientX;
    canvas.setPointerCapture(pointer);
  });
  canvas.addEventListener("pointermove", event => {
    if (event.pointerId !== pointer) return;
    rotate((lastX - event.clientX) * .013);
    lastX = event.clientX;
  });
  for (const type of ["lostpointercapture", "pointercancel"]) canvas.addEventListener(type, () => { pointer = null; });
  canvas.addEventListener("keydown", event => {
    const delta = { ArrowLeft: .2, ArrowRight: -.2 }[event.key];
    if (!delta) return;
    event.preventDefault();
    rotate(delta);
  });
  new win.ResizeObserver(schedule).observe(canvas);
  doc.addEventListener("carrot:showroomready", schedule);
  doc.addEventListener("visibilitychange", schedule);

  return {
    update(next) {
      if (next.id !== skin?.id) {
        fallback = false;
        win.clearTimeout(timer);
        timer = win.setTimeout(() => { fallback = true; schedule(); }, MODEL_WAIT_MS);
      }
      skin = next;
      schedule();
    },
  };
}
