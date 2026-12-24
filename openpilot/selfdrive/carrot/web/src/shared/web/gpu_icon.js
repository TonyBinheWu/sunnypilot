// Size of the eGPU sign on the C4 and C3X screen, with a preview in the proportions of the real screen.
export const GPU_ICON = Object.freeze({ key: "device_gpu_icon_size", min: 60, max: 220, step: 10, normal: 100 });
const SVG = "http://www.w3.org/2000/svg";

export function gpuIconSize(value) {
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? Math.max(GPU_ICON.min, Math.min(GPU_ICON.max, Math.round(n / GPU_ICON.step) * GPU_ICON.step)) : GPU_ICON.normal;
}

/** Screen and sign in device pixels, as drawn by ui/onroad/scene_instruments.py graphics_card. */
export function gpuIconBox(device, percent) {
  const large = device === "tizi" || device === "tici";
  const [width, height, base, right] = large ? [2160, 1080, 2.25, 2160 - 30 - 192 - 24] : [536, 240, 1, 524];
  const scale = base * gpuIconSize(percent) / 100;
  return { width, height, scale, x: right - 44 * scale, y: 10 * base, w: 44 * scale, h: 30 * scale };
}

/** Sends the newest value only, one request at a time, so that dragging shows on the device at once. */
export function latestSender(send, onResult) {
  let next, busy = false;
  return async value => {
    next = value;
    if (busy) return;
    busy = true;
    try {
      while (next !== undefined) {
        const current = next;
        next = undefined;
        try { await send(current); if (next === undefined) onResult?.(true); }
        catch { if (next === undefined) onResult?.(false); }
      }
    } finally { busy = false; }
  };
}

/** labels: {title, smaller, larger, reset, saved, failed, note}. get and set read and store the percentage. */
export function createGpuIconControl(doc, { get, set, labels, device = () => "mici" }) {
  const make = (tag, props = {}, ...children) => {
    const node = doc.createElement(tag);
    for (const [key, value] of Object.entries(props)) node.setAttribute(key, value);
    node.append(...children);
    return node;
  };
  const shape = (tag, props, ...children) => {
    const node = doc.createElementNS(SVG, tag);
    for (const [key, value] of Object.entries(props)) node.setAttribute(key, value);
    node.append(...children);
    return node;
  };
  const box = (x, y, width, height, fill, rx = 0) => shape("rect", { x, y, width, height, fill, rx });
  const ink = "#5cf2ab", back = "#071522";
  const fan = x => [box(x - 4.6, 9.9, 9.2, 9.2, ink, 4.6), box(x - 3, 11.5, 6, 6, back, 3), box(x - 1, 13.5, 2, 2, ink, 1)];
  const sign = shape("g", {}, box(0, 0, 44, 30, back, 7.8), box(6, 6, 2, 18, ink), box(8, 7, 28, 15, ink, 1.9), box(9.6, 8.6, 24.8, 11.8, back, 1.5),
    box(13, 22, 13, 2, ink), ...fan(16), ...fan(28), box(32, 18, 10, 10, back, 5), box(34, 20, 6, 6, ink, 3));
  const screen = shape("svg", { role: "img", "aria-label": labels.title });
  const range = make("input", { type: "range", min: GPU_ICON.min, max: GPU_ICON.max, step: GPU_ICON.step, "aria-label": labels.title });
  const output = make("output"), status = make("p", { role: "status" });
  const button = (label, text, press) => { const node = make("button", { type: "button", "aria-label": label }, text); node.onclick = press; return node; };
  const minus = button(labels.smaller, "−", () => change(Number(range.value) - GPU_ICON.step));
  const plus = button(labels.larger, "+", () => change(Number(range.value) + GPU_ICON.step));
  const reset = button(labels.reset, labels.reset, () => change(GPU_ICON.normal));
  const element = make("div", { class: "gpu-icon-control" }, screen, make("div", { class: "gpu-icon-control__row" }, minus, range, plus, output, reset), status);
  let touched = false;
  const store = latestSender(async value => {
    await set(value);
    // A page from before an update ignores settings it does not know.
    if (gpuIconSize(get()) !== value) throw new Error("not stored");
  }, ok => {
    status.textContent = ok ? labels.saved : labels.failed;
    touched = false;
    if (!ok) paint(gpuIconSize(get()));
  });

  function paint(percent) {
    const at = gpuIconBox(device(), percent), unit = at.height / 240;
    screen.setAttribute("viewBox", `0 0 ${at.width} ${at.height}`);
    sign.setAttribute("transform", `translate(${at.x} ${at.y}) scale(${at.scale})`);
    screen.replaceChildren(box(0, 0, at.width, at.height, "#1b4a66", 22 * unit),
      shape("path", { d: `M${at.width * .5 - 14 * unit} ${100 * unit}h${28 * unit}l${90 * unit} ${140 * unit}h${-208 * unit}z`, fill: "#0b2c42" }),
      box(8 * unit, 106 * unit, 96 * unit, 126 * unit, "#061320", 26 * unit), sign);
    range.value = String(percent);
    output.textContent = percent + "%";
    minus.disabled = percent <= GPU_ICON.min;
    plus.disabled = percent >= GPU_ICON.max;
  }
  function change(value) {
    const percent = gpuIconSize(value);
    touched = true;
    status.textContent = "";
    paint(percent);
    void store(percent);
  }
  range.oninput = () => change(range.value);
  const update = () => { if (!touched) paint(gpuIconSize(get())); };
  status.textContent = labels.note;
  update();
  return { element, update };
}
