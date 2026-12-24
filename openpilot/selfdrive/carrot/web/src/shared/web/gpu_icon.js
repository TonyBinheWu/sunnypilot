// Sizes of the eGPU sign and the steering wheel on the C4 and C3X screen, with a preview in the proportions of the real screen.
export const GPU_ICON = Object.freeze({ key: "device_gpu_icon_size", min: 60, max: 220, step: 10, normal: 100 });
export const WHEEL_ICON = Object.freeze({ ...GPU_ICON, key: "device_wheel_icon_size", max: 180 });
export const ICONS_LINKED = "device_icons_linked";
const SVG = "http://www.w3.org/2000/svg";

export function iconSize(value, icon = GPU_ICON) {
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? Math.max(icon.min, Math.min(icon.max, Math.round(n / icon.step) * icon.step)) : icon.normal;
}

/** One change as the settings to store: linked sizes stay equal, within the smaller of the two ranges. */
export function iconChange(icon, value, linked) {
  if (!linked) return { [icon.key]: iconSize(value, icon) };
  const both = iconSize(value, WHEEL_ICON);
  return { [GPU_ICON.key]: both, [WHEEL_ICON.key]: both };
}

/** Screen, sign and wheel in device pixels, as drawn by the two hud_renderer.py. */
export function iconBoxes(device, percent, wheelPercent = 100) {
  const large = device === "tizi" || device === "tici", grow = iconSize(wheelPercent, WHEEL_ICON) / 100;
  const width = large ? 2160 : 536, height = large ? 1080 : 240, base = large ? 2.25 : 1;
  const wheel = large ? { size: 192 * grow, x: width - 30 - 192 * grow, y: 30 } : { size: 31 * grow, x: 12.5, y: 14.5 };
  const scale = base * iconSize(percent) / 100, right = large ? wheel.x - 24 : 518;
  return { width, height, scale, x: right - 44 * scale, y: 10 * base, w: 44 * scale, h: 30 * scale, wheel };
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

/** labels: {title, wheel, both, together, apart, smaller, larger, reset, saved, failed, note}. get(key) reads a setting, set({key: value}) stores several. */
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
  const wheel = shape("g", { fill: "none", stroke: "#2fe04a", "stroke-width": 4 }, shape("circle", { cx: 20, cy: 20, r: 17 }), shape("path", { d: "M4 18h11m10 0h11M20 25v11" }),
    shape("circle", { cx: 20, cy: 20, r: 4, fill: "#ff8a1f", stroke: "none" }));
  const screen = shape("svg", { role: "img", "aria-label": labels.title });
  const status = make("p", { role: "status" });
  const button = (label, text, press) => { const node = make("button", { type: "button", "aria-label": label }, text); node.onclick = press; return node; };

  function slider(icon) {
    const name = make("span"), range = make("input", { type: "range", min: icon.min, max: icon.max, step: icon.step }), output = make("output");
    const minus = button(labels.smaller, "−", () => change(icon, Number(range.value) - icon.step)), plus = button(labels.larger, "+", () => change(icon, Number(range.value) + icon.step));
    range.oninput = () => change(icon, range.value);
    const element = make("div", { class: "gpu-icon-control__row" }, name, minus, range, plus, output, button(labels.reset, labels.reset, () => change(icon, icon.normal)));
    return { element, show(percent, text, max) {
      name.textContent = text; range.setAttribute("aria-label", text); range.max = String(max); range.value = String(percent); output.textContent = percent + "%";
      minus.disabled = percent <= icon.min; plus.disabled = percent >= max;
    } };
  }
  const gpuRow = slider(GPU_ICON), wheelRow = slider(WHEEL_ICON);
  const modes = [[true, labels.together], [false, labels.apart]].map(([linked, text]) => {
    const node = button(text, text, () => {
      if (linked !== shown.linked) apply({ [ICONS_LINKED]: linked, ...(linked ? iconChange(GPU_ICON, shown.gpu, true) : {}) });
    });
    return [linked, node];
  });
  const element = make("div", { class: "gpu-icon-control" }, screen, make("div", { class: "gpu-icon-control__modes", role: "group", "aria-label": labels.title }, ...modes.map(m => m[1])),
    gpuRow.element, wheelRow.element, status);
  let touched = false, waiting = {}, shown;
  const stored = () => ({ gpu: iconSize(get(GPU_ICON.key)), wheel: iconSize(get(WHEEL_ICON.key), WHEEL_ICON), linked: ![false, "0", "false"].includes(get(ICONS_LINKED)) });
  const store = latestSender(async () => {
    const values = waiting;
    waiting = {};
    await set(values);
    // A page from before an update ignores settings it does not know.
    for (const [key, value] of Object.entries(values)) if (!(key in waiting) && String(get(key)) !== String(value)) throw new Error("not stored");
  }, ok => {
    status.textContent = ok ? labels.saved : labels.failed;
    touched = false;
    if (!ok) { waiting = {}; paint(stored()); }
  });

  function paint(value) {
    shown = value;
    const at = iconBoxes(device(), value.gpu, value.wheel), unit = at.height / 240;
    screen.setAttribute("viewBox", `0 0 ${at.width} ${at.height}`);
    sign.setAttribute("transform", `translate(${at.x} ${at.y}) scale(${at.scale})`);
    wheel.setAttribute("transform", `translate(${at.wheel.x} ${at.wheel.y}) scale(${at.wheel.size / 40})`);
    screen.replaceChildren(box(0, 0, at.width, at.height, "#1b4a66", 22 * unit),
      shape("path", { d: `M${at.width * .5 - 14 * unit} ${100 * unit}h${28 * unit}l${90 * unit} ${140 * unit}h${-208 * unit}z`, fill: "#0b2c42" }),
      box(8 * unit, 118 * unit, 96 * unit, 114 * unit, "#061320", 26 * unit), sign, wheel);
    gpuRow.show(value.gpu, value.linked ? labels.both : labels.title, value.linked ? WHEEL_ICON.max : GPU_ICON.max);
    wheelRow.show(value.wheel, labels.wheel, WHEEL_ICON.max);
    wheelRow.element.hidden = value.linked;
    for (const [linked, node] of modes) node.setAttribute("aria-pressed", String(linked === value.linked));
  }
  function apply(values) {
    touched = true;
    status.textContent = "";
    Object.assign(waiting, values);
    paint({ gpu: values[GPU_ICON.key] ?? shown.gpu, wheel: values[WHEEL_ICON.key] ?? shown.wheel, linked: values[ICONS_LINKED] ?? shown.linked });
    void store(true);
  }
  const change = (icon, value) => apply(iconChange(icon, value, shown.linked));
  const update = () => { if (!touched) paint(stored()); };
  status.textContent = labels.note;
  update();
  return { element, update };
}
