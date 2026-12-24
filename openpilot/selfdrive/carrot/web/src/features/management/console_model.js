// Pure presentation rules of the simplified home.
const ALPAMAYO = new Set(["lat2v", "alpamayo-2-edge-c4", "alpamayo-2-edge-c4-r2"]);

/** Cruise sync (2) is legacy: keep it visible only for vehicles that already use it. */
export const FULL_BRANDS = ["hyundai", "toyota"];  // as in common/vehicle_profile.py

/** The saved cars with the one in use first, then the last used. */
export function vehicleProfiles(value) {
  return [...(value?.vehicles || [])].sort((a, b) => (b.id === value.active) - (a.id === value.active) || b.used - a.used)
    .map(item => ({ ...item, name: item.name.replaceAll("_", " "), active: item.id === value.active, date: item.used > 0 ? new Date(item.used * 1000) : null,
      model: item.platform.replaceAll("_", " ") }));
}

export function harnessChoices(current) {
  return current === 2 ? [0, 1, 2, 3] : [0, 1, 3];
}

/** Steering settings in the order they are shown. Only what this car can use is listed. */
export function steeringGroups(steering) {
  const has = names => names.filter(name => steering?.choices?.[name] || steering?.ranges?.[name]);
  return [["servo", has(["Ev6AngleServo", "Ev6ServoLearning"])], ["torque", has(["SteerSpeedBands", "KiaTaco2Torque", "CustomSteerMax"])],
    ["assist", has(["LowSpeedSteerReserve", "HkgPhase1Assist", "KiaTurnInAssist"])],
    ["fine", has(["SteerActuatorDelay", "LatSmoothSec", "CustomSR", "CustomSteerDeltaUp", "CustomSteerDeltaDown"])]].filter(([, names]) => names.length);
}
/** Minutes the device stays on after the car is off, like the menu on the device. 0 is right after. */
export function powerChoices(current) {
  const presets = [0, 5, 10, 30, 60, 180, 600, 1440];
  return Number.isFinite(current) && !presets.includes(current) ? [...presets, current].sort((a, b) => a - b) : presets;
}
export const powerLabel = minutes => minutes <= 0 ? ["powerNow"] : minutes % 60 ? ["minutes", { count: minutes }] : ["hours", { count: minutes / 60 }];
export const stepValue = (value, step, [low, high]) => Math.max(low, Math.min(high, Math.round((Number.isFinite(value) ? value : low) + step)));

export function modelSummary(selector, models) {
  const name = id => models.find(model => model.id === id)?.name || id || "—";
  const used = choice => choice.primary === "internal" ? name(choice.small) : [name(choice.large), name(choice.small)].join(" / ");
  const job = selector.job || {}, install = selector.lat2v_install || {};
  const preparing = job.state === "preparing" || install.state === "preparing";
  const transfer = job.state === "preparing" ? job.progress : install.progress;
  const percent = preparing && transfer?.phase === "downloading" && transfer.total > 0
    ? Math.max(0, Math.min(100, Math.floor(100 * transfer.received / transfer.total))) : null;
  return {
    current: used(selector.boot), next: used(selector.next),
    pending: ["small", "large", "primary"].some(key => selector.boot[key] !== selector.next[key]),
    preparing, percent, job: name(job.state === "preparing" ? job.model : install.model || "lat2v"),
    failed: job.state === "failed" || install.state === "failed", detail: job.detail || install.detail || "",
  };
}

export function modelRows(models, selector, size, query = "") {
  const term = query.trim().toLowerCase();
  const canQueue = selector.lat2v_supported !== false && (!selector.lat2v_park_block || selector.lat2v_park_block === "forced_offroad");
  return models.filter(model => model.size === size && (model.name + " " + model.source).toLowerCase().includes(term))
    .map(model => ({ ...model, selected: selector.next[size] === model.id, disabled: ALPAMAYO.has(model.id) && !canQueue }))
    .sort((a, b) => b.selected - a.selected);
}

export function updateState(git) {
  if (!git || git.error || git.state === "error") return { key: "updateUnknown", count: 0 };
  return git.behind > 0 ? { key: "updateReady", count: git.behind } : { key: "upToDate", count: 0 };
}

export function resourceValues(data) {
  const cores = (data?.cores || []).filter(Number.isFinite), memory = data?.memory;
  const temperatures = (data?.temps || []).map(pair => pair[1]).filter(Number.isFinite);
  const percent = value => Number.isFinite(value) ? Math.round(value) + "%" : "—";
  return {
    cpu: percent(cores.length ? cores.reduce((a, b) => a + b, 0) / cores.length : null), gpu: percent(data?.gpu),
    memory: percent(memory?.total > 0 && Number.isFinite(memory.free) ? (1 - memory.free / memory.total) * 100 : memory?.percent),
    temperature: temperatures.length ? Math.round(Math.max(...temperatures)) + " °C" : "—",
  };
}

/** Rows of the vehicle card. The car decides between traction battery and fuel; an unreadable value is said, never guessed. */
export function vehicleRows(info) {
  const distance = km => info.metric === false ? (km / 1.609344).toFixed(1) + " mi" : km.toFixed(1) + " km";
  const energy = { electric: ["highVoltage"], hybrid: ["fuelLevel"], fuel: ["fuelLevel"] }[info.powertrain] || [];
  const { last, total } = info.distance;
  return {
    vehicle: [["lowVoltage", Number.isFinite(info.voltage) ? info.voltage.toFixed(1) + " V" : "—", Number.isFinite(info.voltage) && info.voltage < 11.8 ? "bad" : null],
      ...energy.map(name => [name, Number.isFinite(info.level) ? info.level + "%" : null, null,
        ...(info.level_at_start ? [Number.isFinite(info.level) ? "levelAtStart" : "levelNoAnswer"] : [])])],
    last: { name: info.distance.driving ? "thisTrip" : "lastTrip", value: distance(last.driven), assisted: distance(last.assisted) },
    total: [["assistedTotal", distance(total.assisted)], ["assistedBoth", distance(total.both)],
      ["assistedLong", distance(total.longitudinal)], ["assistedLat", distance(total.lateral)]],
  };
}

export const attentionChecks = checks => checks.filter(check => check.level === "warn" || check.level === "error");
