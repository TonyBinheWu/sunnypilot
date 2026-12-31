// Simplified home: vehicle status, five sections and a dock. One column on phones, two on tablets, three on wide screens.
import { resolveVehicleSkin } from "../cockpit/vehicle.js";
import { STEERING, openRecommended, recommendedTitle } from "../tools/recommended.js";
import { diagnosticText } from "../tools/diagnostics/messages.js";
import { createGpuIconControl } from "../../shared/web/gpu_icon.js";
import { consoleText as t } from "./console_text.js";
import { createVehicleView, homeVehicle } from "./vehicle_view.js";
import { FULL_BRANDS, attentionChecks, harnessChoices, modelRows, modelSummary, powerChoices, powerLabel, resourceValues, steeringGroups, stepValue, updateState, vehicleProfiles, vehicleRows } from "./console_model.js";

const SECTIONS = [["car", "car-front"], ["model", "boxes"], ["maps", "signpost-split"], ["screen", "display"], ["software", "cloud-download"], ["diagnostics", "heart-pulse"], ["advanced", "sliders"]];
const REGIONS = { taiwan: "TW", "south-korea": "KR", andorra: "AD", luxembourg: "LU" };
const NAV_BUSY = { downloading: "navDownloading", verifying: "navVerifying" };
const MAP_BUSY = { downloading: "mapDownloading", uploading: "mapUploading", verifying: "mapVerifying" };
const NAMES = new Set(SECTIONS.map(([name]) => name));
const WIDE = "(min-width: 700px), (min-width: 560px) and (max-height: 480px)";
const INTERVAL = { model: 2000, maps: 1500, diagnostics: 5000 };

function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key in node && typeof value !== "string") node[key] = value;
    else if (value != null) node.setAttribute(key, value);
  }
  if (tag === "button" && !props.type) node.type = "button";
  node.append(...children.filter(child => child != null && child !== false));
  return node;
}
const icon = name => h("i", { class: "manager-icon manager-icon-" + name, "aria-hidden": "true" });

async function request(path, { signal, body } = {}) {
  const response = await fetch(path, {
    cache: "no-store", credentials: "same-origin", signal,
    ...(body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.ok === false) throw Object.assign(new Error(data.error || String(response.status)), { payload: data });
  return data;
}
const quiet = (path, signal) => request(path, { signal }).catch(() => null);
const toast = (message, tone) => window.showAppToast?.(message, tone ? { tone } : {});
const confirm = (message, title, confirmLabel) => window.appConfirm(message, { title, confirmLabel });

export function installConsole(page, { navigate, toggleTheme }) {
  const media = window.matchMedia(WIDE);
  const state = { section: null, size: "small", query: "", vehicle: undefined, profiles: undefined, values: {}, library: undefined, models: null,
    maps: undefined, country: null, steering: undefined, draft: {}, bandDraft: null, bandRow: 0, git: undefined, info: null, resources: null, checks: undefined, updating: null, busy: false };
  const signatures = new Map();
  let active = false, generation = 0, controller = null, timer = null, lastVehicle = 0;

  const canvas = h("canvas", { role: "img", tabindex: "0" });
  const credit = h("small", { class: "tc-car__credit" });
  const vehicleView = createVehicleView(canvas, credit);
  const carName = h("h1", { class: "tc-car__name" });
  const carState = h("p", { class: "tc-car__state", role: "status" });
  const themeButton = h("button", { class: "tc-round", onclick: () => { toggleTheme(); refresh(); } });
  const rail = h("nav", { class: "tc-rail" });
  const title = h("h2", { class: "tc-pane__title", tabindex: "-1" });
  const back = h("button", { class: "tc-back", onclick: goBack });
  const body = h("div", { class: "tc-pane__body" });
  const dock = h("nav", { class: "tc-dock" });
  const root = h("div", { class: "tc" },
    h("section", { class: "tc-car" }, themeButton, canvas, carName, carState, credit), rail,
    h("section", { class: "tc-pane" }, h("header", { class: "tc-pane__head" }, back, title), body), dock);
  const buttons = new Map(SECTIONS.map(([name, glyph]) => {
    const label = h("span");
    const button = h("button", { class: "tc-rail__item", onclick: () => open(name) }, icon(glyph), label, h("b", { class: "tc-dot", hidden: true }));
    button.label = label;
    rail.append(button);
    return [name, button];
  }));
  const dockItems = [["controls", "sliders", null], ["view", "display", "deviceVision"], ["map", "map", "/navigation"], ["trips", "clock-history", "logs"]]
    .map(([name, glyph, target]) => {
      const label = h("span");
      const props = { class: "tc-dock__item" };
      const item = target?.startsWith("/") ? h("a", { ...props, href: target }, icon(glyph), label)
        : h("button", { ...props, onclick: () => target ? navigate(target) : close() }, icon(glyph), label);
      if (!target) item.setAttribute("aria-current", "page");
      dock.append(item);
      return [name, label];
    });
  page.replaceChildren(root);
  page.setAttribute("aria-label", "CarrotPilot");
  page.removeAttribute("aria-labelledby");

  /* ---- building blocks ---- */
  const card = (...children) => h("div", { class: "tc-card" }, ...children);
  const fact = (name, value, tone) => h("div", { class: "tc-row" }, h("span", {}, name), h("strong", { class: "tc-value", ...(tone ? { "data-tone": tone } : {}) }, value));
  const note = (text, tone) => h("p", { class: "tc-note", ...(tone ? { "data-tone": tone, role: "status" } : {}) }, text);
  const action = (label, onclick, { primary = false, disabled = false } = {}) =>
    h("button", { class: "tc-button" + (primary ? " tc-button--primary" : ""), disabled, onclick }, label);
  const link = (name, help, target) => {
    const content = [h("span", {}, name, help && h("small", {}, help)), h("b", { class: "tc-chevron", "aria-hidden": "true" })];
    return target.startsWith("/") ? h("a", { class: "tc-row tc-row--link", href: target }, ...content)
      : h("button", { class: "tc-row tc-row--link", onclick: () => navigate(target) }, ...content);
  };
  function segments(name, options, value, onchange, disabled, grid = false) {
    const group = h("div", { class: "tc-segments" + (grid ? " tc-segments--grid" : ""), role: "radiogroup", "aria-label": name });
    const items = options.map(([id, label]) => h("button", { class: "tc-segment", role: "radio", disabled, "aria-checked": String(id === value),
      tabindex: id === value || (value == null && id === options[0][0]) ? "0" : "-1", onclick: () => id !== value && onchange(id, label) }, label));
    // Arrow keys only move focus. Enter or Space selects, because a choice can need confirmation.
    group.addEventListener("keydown", event => {
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
      if (!step) return;
      event.preventDefault();
      items[(items.indexOf(document.activeElement) + step + items.length) % items.length].focus();
    });
    group.append(...items);
    return group;
  }
  // Until the device has answered neither choice is shown as the current one.
  const curveCard = name => card(h("h3", {}, t(name)),
    segments(t(name), [[1, t("on")], [0, t("off")]], state.values[name] === undefined ? null : Number(state.values[name]), value => void saveAssist(name, value), state.busy || state.values[name] === undefined),
    note(t("help_" + name) + " " + t("curvesHelp")));
  const progress = (text, percent) => h("div", { class: "tc-progress", role: "status" }, h("span", {}, text + (percent == null ? "" : " · " + percent + "%")),
    h("div", { class: "tc-bar" + (percent == null ? " tc-bar--busy" : "") }, h("i", { style: percent == null ? "" : `width:${percent}%` })));
  const parked = () => state.vehicle?.offroad === true;
  const restartable = () => state.vehicle?.can_restart ?? parked();
  const parkedNote = () => state.vehicle === null ? note(t("offline"), "warn") : state.vehicle && !parked() ? note(t("needOff"), "warn") : null;

  function navigationData(megabytes) {
    const n = state.navigation;
    if (!n) return null;
    const busy = NAV_BUSY[n.stage];
    return card(h("h3", {}, t("navData")),
      h("div", { class: "tc-row" }, h("strong", { class: "tc-headline", ...(n.ready ? { "data-tone": "good" } : {}) }, t(n.ready ? "navReady" : "navNone")),
        busy ? n.stage === "downloading" && action(t("cancel"), cancelNavigation)
          : action(t(n.ready ? "mapUpdate" : "navDownload"), () => void downloadNavigation(), { primary: !n.ready, disabled: state.busy })),
      busy && progress(t(busy) + (n.total ? ` · ${megabytes(n.received)} / ${megabytes(n.total)}` : ""), n.total && n.stage !== "verifying" ? Math.floor(100 * n.received / n.total) : null),
      !busy && n.stage !== "idle" && note(t("map_" + n.stage), "bad"),
      n.bytes > 0 && fact(t("mapInstalled"), megabytes(n.bytes)),
      n.built && fact(t("navBuilt"), new Date(n.built).toLocaleDateString(document.documentElement.lang || undefined)),
      note(t("navHelp")));
  }

  function profiles() {
    const value = state.profiles;
    if (!value) return null;
    const locked = !value.manage || state.busy, rows = vehicleProfiles(value);
    const row = item => h("div", { class: "tc-row" },
      h("span", item.new ? { "data-tone": "warn" } : {}, item.name, h("small", {}, item.new ? t("profileNew") : [item.model, item.active ? null : item.date ? item.date.toLocaleDateString() : t("profileNever")].filter(Boolean).join(" · "))),
      h("span", { class: "tc-row__actions" }, item.active && !item.new ? h("strong", { class: "tc-value", "data-tone": "good" }, t("profileActive")) : null,
        item.active ? null : action(t("profileUse"), () => void changeProfile("load", item, t("confirmProfileUse", { name: item.name })), { disabled: !parked() || state.busy }),
        action(t(item.new ? "profileKeep" : "profileRename"), () => void nameProfile(item), { disabled: locked, primary: item.new }),
        action(t("profileRemove"), () => void changeProfile("remove", item, t("confirmProfileRemove", { name: item.name })), { disabled: locked })));
    const save = value.present && !value.present.saved && value.vehicles.length < value.limit;
    return card(h("h3", {}, t("profiles")), note(t("profilesHelp")),
      !value.manage ? note(t("profilePark"), "warn") : !parked() && rows.some(item => !item.active) ? note(t("profileUseOff")) : null,
      rows.length ? h("div", { class: "tc-row" }, h("span", {}, t("profilesAuto")), segments(t("profilesAuto"), [[true, t("profileOn")], [false, t("profileOff")]], value.auto,
        on => void sendProfile({ action: "auto", on }), locked)) : note(t("profileNone")),
      ...rows.map(row), save ? h("div", { class: "tc-row" }, h("span", {}, value.present.platform.replaceAll("_", " ")),
        action(t("profileSave"), () => void nameProfile(null), { primary: true, disabled: locked })) : null,
      !value.present && !rows.length ? note(t("profileDrive")) : null);
  }

  // Turns and road edges are known to the large models, the small one on the device can be helped.
  function smallModelAssist() {
    const on = name => ({ 1: true, true: true, 0: false, false: false }[state.values[name]]), edge = on("RoadEdgeLaneChange"), turn = on("SunnyLaneTurn");
    if (edge === undefined || turn === undefined) return null;
    const choice = (name, label, help, value) => h("div", { class: "tc-setting" }, h("span", {}, t(label), h("small", {}, t(help))),
      segments(t(label), [[true, t("on")], [false, t("off")]], value, next => void saveAssist(name, next ? 1 : 0), state.busy));
    const range = [10, 32], current = Number(state.values.SunnyLaneTurnKph) || 32, value = state.turnDraft ?? current;
    const step = (label, glyph, by) => h("button", { class: "tc-step", "aria-label": t("laneTurnSpeed") + " " + t(label), disabled: state.busy || stepValue(value, by, range) === value,
      onclick: () => { state.turnDraft = stepValue(value, by, range); render(true); } }, glyph);
    return card(h("h3", {}, t("smallAssist")), choice("RoadEdgeLaneChange", "roadEdge", "roadEdgeHelp", edge), choice("SunnyLaneTurn", "laneTurn", "laneTurnHelp", turn),
      turn && h("div", { class: "tc-row" }, h("span", {}, t("laneTurnSpeed")), h("div", { class: "tc-stepper" }, step("less", "−", -1), h("output", {}, value + " km/h"), step("more", "+", 1),
        value !== current && action(t("apply"), () => void saveAssist("SunnyLaneTurnKph", value), { primary: true, disabled: state.busy }))),
      note(t("smallAssistHelp")));
  }

  function language() {
    const options = window.CarrotDeviceLanguageOptions || [], current = String(state.values.LanguageSetting || "").replace(/^main_/, "");
    if (!current || !options.length) return null;
    const select = h("select", { class: "tc-search", "aria-label": t("language"), disabled: state.busy, onchange: () => void saveLanguage(select.value) },
      ...options.map(({ code, name }) => h("option", { value: code, selected: code.replace(/^main_/, "") === current }, name)));
    return card(h("h3", {}, t("language")), select, note(t("languageHelp")),
      state.newLanguage && h("div", { class: "tc-row" }, h("span", {}, t("languageRestart")), restartButton()));
  }

  /* ---- sections ---- */
  const draw = {
    car() {
      const v = state.vehicle;
      if (!v) return [note(t(v === null ? "offline" : "loading"))];
      const known = Boolean(v.brand);
      const choose = (key, name) => (value, label) => void saveHarness(key, value, t(name), label);
      const picker = window.openCarPickerFlow && h("button", { class: "tc-button", onclick: () => window.openCarPickerFlow() }, t("change"));
      return [
        card(h("div", { class: "tc-row" }, h("span", {}, t("vehicle"), h("small", {}, identity() || t("noCar"))), picker),
          known && fact(t("features"), t(FULL_BRANDS.includes(v.brand) ? "full" : "basic")),
          known && v.brand === "hyundai" && fact(t("platform"), v.canfd ? (v.hda2 ? "HDA2" : "HDA1") : t("classic")),
          known && fact(t("longitudinal"), v.longitudinal === "openpilot" ? "openpilot" : t("stock")),
          fact(t("harness"), t("harness_" + v.harness), { ok: "good", mismatch: "bad" }[v.harness])),
        profiles(),
        language(),
        ...(known && !v.canfd ? [] : [
          parkedNote(),
          card(h("h3", {}, t("connector")), segments(t("connector"), [2, 0, 1].map(id => [id, t("hda_" + id)]), v.settings.CanfdHDA2,
            choose("CanfdHDA2", "connector"), !parked() || state.busy), note(t("connectorHelp"))),
          card(h("h3", {}, t("scc")), segments(t("scc"), harnessChoices(v.settings.HyundaiCameraSCC).map(id => [id, t("scc_" + id)]), v.settings.HyundaiCameraSCC,
            choose("HyundaiCameraSCC", "scc"), !parked() || state.busy), note(t("sccHelp"))),
        ].filter(Boolean)),
      ];
    },
    model() {
      const selector = state.library?.selector;
      const details = [smallModelAssist(), card(link(t("modelDetails"), null, "models"))].filter(Boolean);
      if (!selector || !state.models) return [note(t(state.library === null || state.models === undefined ? "offline" : "loading")), ...details];
      const info = modelSummary(selector, state.models);
      const locked = !selector.offroad || info.preparing || state.busy;
      const list = h("div", { class: "tc-card tc-models", role: "radiogroup", "aria-label": t(state.size) });
      function fill() {
        const rows = modelRows(state.models, selector, state.size, state.query);
        list.replaceChildren(...(rows.length ? rows.map(row => h("button", { class: "tc-row tc-model", role: "radio", "aria-checked": String(row.selected),
          disabled: locked || row.disabled, onclick: () => !row.selected && void saveModel(state.size, row.id, row.name) },
          h("span", {}, row.name, h("small", {}, row.source)), h("b", { class: "tc-check", "aria-hidden": "true" }))) : [note(t("noModel"))]));
      }
      const search = h("input", { class: "tc-search", type: "search", placeholder: t("findModel"), "aria-label": t("findModel"),
        oninput: () => { state.query = search.value; fill(); } });
      search.value = state.query;
      fill();
      return [
        !selector.offroad && note(t("needOff"), "warn"),
        card(fact(t("current"), info.current), info.pending && fact(t("next"), info.next),
          info.preparing && progress(t("preparing") + " · " + info.job, info.percent),
          info.failed && note(info.detail || t("modelFailed"), "bad"),
          info.pending && !info.preparing && h("div", { class: "tc-row" }, h("span", {}, t("modelSaved")), restartButton())),
        card(h("h3", {}, t("primary")), segments(t("primary"), ["internal", "auto"].map(id => [id, t("primary_" + id)]), selector.next.primary,
          (id, label) => void saveModel("primary", id, label), locked)),
        segments(t("size"), ["small", "large"].map(id => [id, t(id)]), state.size, id => { state.size = id; state.query = ""; render(true); }),
        search, list, ...details,
      ];
    },
    maps() {
      const m = state.maps;
      if (!m) return [note(t(m === null ? "offline" : "loading"))];
      const region = id => {
        try { return new Intl.DisplayNames([document.documentElement.lang || "en"], { type: "region" }).of(REGIONS[id]) || id; } catch { return id; }
      };
      const country = state.country || m.installed?.country || "taiwan", busy = MAP_BUSY[m.stage], megabytes = n => Math.round(n / 1e6) + " MB";
      const file = h("input", { type: "file", accept: ".mbtiles", hidden: true, onchange: () => file.files[0] && void importMap(file.files[0], country) });
      const scene = window.getWebSettingByKey?.("vision_osm_world") !== false;
      return [
        card(h("div", { class: "tc-row" }, h("strong", { class: "tc-headline", ...(m.installed ? { "data-tone": "good" } : {}) }, t(m.installed ? "mapReady" : "mapNone")),
          busy ? m.stage === "downloading" && action(t("cancel"), cancelMap)
            : action(t(m.installed?.country === country ? "mapUpdate" : "mapDownload"), () => void downloadMap(country, region(country)), { primary: !m.installed, disabled: state.busy })),
          busy && progress(t(busy) + (m.total ? ` · ${megabytes(m.received)} / ${megabytes(m.total)}` : ""), m.total && m.stage !== "verifying" ? Math.floor(100 * m.received / m.total) : null),
          !busy && m.stage !== "idle" && note(t("map_" + m.stage), "bad"),
          m.installed && fact(t("mapInstalled"), region(m.installed.country) + " · " + megabytes(m.installed.bytes)),
          m.installed && fact(t("mapDate"), new Date(m.installed.installedAt).toLocaleDateString(document.documentElement.lang || undefined)),
          note(t("mapSize"))),
        card(h("h3", {}, t("mapCountry")), segments(t("mapCountry"), m.countries.map(id => [id, region(id)]), country, id => { state.country = id; render(true); }, Boolean(busy))),
        card(h("div", { class: "tc-row" }, h("span", {}, t("mapImport"), h("small", {}, t("mapImportHelp"))), action(t("mapImport"), () => file.click(), { disabled: Boolean(busy) || state.busy }), file),
          h("a", { class: "tc-row tc-row--link", href: "https://download.geofabrik.de/asia/taiwan.html", target: "_blank", rel: "noopener noreferrer" }, h("span", {}, t("mapSource"), h("small", {}, "Geofabrik")), h("b", { class: "tc-chevron", "aria-hidden": "true" }))),
        window.setWebSettingByKey && card(h("h3", {}, t("mapScene")), segments(t("mapScene"), [[true, t("on")], [false, t("off")]], scene, value => void setScene(value), state.busy)),
        ...["SunnyVisionCurve", "SunnyMapCurve"].map(curveCard),
        navigationData(megabytes),
        note("© OpenStreetMap contributors"),
      ];
    },
    screen() {
      if (!window.setWebSettingByKey) return [note(t("offline"))];
      const control = createGpuIconControl(document, {
        get: key => window.getWebSettingByKey?.(key),
        set: async values => { for (const [key, value] of Object.entries(values)) await window.setWebSettingByKey(key, typeof value === "number" ? String(value) : value); },
        device: () => state.values?.DeviceType,
        labels: { title: t("gpuIconOnly"), wheel: t("wheelIcon"), both: t("bothIcons"), together: t("iconsTogether"), apart: t("iconsApart"), smaller: t("less"), larger: t("more"), reset: t("reset"), saved: t("gpuIconSaved"), failed: t("saveFailed"), note: t("gpuIconHelp") },
      });
      const light = { 0: 0, 1: 1, 2: 2 }[state.values.DeviceSceneLight];
      const flowing = { 1: true, true: true, 0: false, false: false }[state.values.RainbowMode];
      const aside = { 1: true, true: true, 0: false, false: false }[state.values.GiveWayBeside];
      const suggest = { 1: true, true: true, 0: false, false: false }[state.values.SuggestLaneChange];
      const surround = { 1: true, true: true, 0: false, false: false }[state.values.ShowSurroundings];
      return [card(h("h3", {}, t("gpuIcon")), control.element),
        surround === undefined ? null : card(h("h3", {}, t("surround")), segments(t("surround"), [[true, t("on")], [false, t("off")]], surround, value => void saveSwitch("ShowSurroundings", value), state.busy), note(t("surroundHelp"))),
        suggest === undefined ? null : card(h("h3", {}, t("suggestLane")), segments(t("suggestLane"), [[true, t("on")], [false, t("off")]], suggest, value => void saveSwitch("SuggestLaneChange", value), state.busy), note(t("suggestLaneHelp"))),
        aside === undefined ? null : card(h("h3", {}, t("giveWay")), segments(t("giveWay"), [[true, t("on")], [false, t("off")]], aside, value => void saveSwitch("GiveWayBeside", value), state.busy), note(t("giveWayHelp"))),
        flowing === undefined ? null : card(h("h3", {}, t("rainbowPath")), segments(t("rainbowPath"), [[true, t("on")], [false, t("off")]], flowing, value => void saveRainbow(value), state.busy), note(t("rainbowPathHelp"))),
        light === undefined ? null : card(h("h3", {}, t("dayNight")), segments(t("dayNight"), [[0, t("dayNightAuto")], [1, t("dayNightDay")], [2, t("dayNightNight")]], light, value => void saveLight(value), state.busy), note(t("dayNightHelp")))];
    },
    software() {
      const update = updateState(state.git);
      const values = state.values;
      const device = { tici: "C3", tizi: "C3X", mici: "C4" }[values.DeviceType] || values.DeviceType || "—";
      const job = state.updating;
      const auto = automaticUpdates();
      return [
        state.vehicle === null && note(t("offline"), "warn"),
        card(h("div", { class: "tc-row" }, h("strong", { class: "tc-headline" }, state.git === undefined ? t("loading") : t(update.key, { count: update.count })),
          job?.active ? null : update.count ? action(t("install"), installUpdate, { primary: true, disabled: state.busy })
            : action(t("check"), () => void checkUpdate(), { disabled: state.busy })),
          job?.active && progress(t("updating"), job.percent),
          job?.message && note(job.message, job.failed ? "bad" : "good")),
        auto === null ? null : card(h("h3", {}, t("autoUpdate")), segments(t("autoUpdate"), [[1, t("on")], [0, t("off")]], auto, value => void saveAutomaticUpdates(value), state.busy), note(t("autoUpdateHelp"))),
        card(h("div", { class: "tc-row" }, h("span", {}, t("restart"), h("small", {}, t("restartHelp"))), restartButton()),
          state.vehicle && !restartable() && note(t("restartNeedsPark"), "warn"),
          h("div", { class: "tc-row" }, h("span", {}, t("powerOff"), h("small", {}, t("powerOffHelp"))), powerButton())),
        card(h("h3", {}, t("autoPower")), segments(t("autoPower"), powerChoices(powerTime()).map(id => [id, t(...powerLabel(id))]), powerTime(),
          id => void savePower(id), !state.vehicle || powerTime() == null || state.busy, true), note(t("autoPowerHelp"))),
        card(fact(t("device"), device), fact(t("branch"), values.GitBranch || "—"),
          fact(t("version"), [values.Version, String(values.GitCommit || "").slice(0, 9)].filter(Boolean).join(" · ") || "—"),
          fact(t("released"), /\d{4}-\d{2}-\d{2}/.exec(values.GitCommitDate || "")?.[0] || "—")),
      ];
    },
    diagnostics() {
      const cells = resourceValues(state.resources);
      const problems = state.checks && attentionChecks(state.checks);
      const info = state.info && vehicleRows(state.info);
      return [
        info && card(h("h3", {}, t("vehicleInfo")), ...info.vehicle.map(([name, value, tone, source]) => fact(t(name), value === null ? t(source || "levelMissing") : source ? t(source, { level: value }) : value, tone))),
        info && card(h("h3", {}, t("distances")), h("div", { class: "tc-row" }, h("span", {}, t(info.last.name), h("small", {}, t("tripAssisted", { distance: info.last.assisted }))),
          h("strong", { class: "tc-value" }, info.last.value)), ...info.total.map(([name, value]) => fact(t(name), value)), note(t("distanceHelp"))),
        h("div", { class: "tc-metrics" }, ...Object.entries(cells).map(([name, value]) => h("div", { class: "tc-card" }, h("span", {}, t(name)), h("strong", {}, value)))),
        card(h("strong", { class: "tc-headline", ...(problems ? { "data-tone": problems.length ? "warn" : "good" } : {}) },
          state.checks === undefined ? t("loading") : state.checks === null ? t("offline") : problems.length ? t("attention", { count: problems.length }) : t("healthy")),
          ...(problems || []).map(check => h("details", { class: "tc-check-item" }, h("summary", {}, diagnosticText(check.code)), note(diagnosticText(check.code + "_help"))))),
        window.CarrotSelfDiagnostics?.open && card(h("button", { class: "tc-row tc-row--link", onclick: () => void window.CarrotSelfDiagnostics.open() },
          h("span", {}, t("fullCheck")), h("b", { class: "tc-chevron", "aria-hidden": "true" }))),
        card(link(t("trips"), null, "logs")),
      ];
    },
    advanced: () => [
      note(t("advancedHelp"), "warn"),
      ...steeringCards(),
      card(h("a", { class: "tc-row tc-row--link", href: "/download/params_backup.json", download: "" }, h("span", {}, t("backup")), h("b", { class: "tc-chevron", "aria-hidden": "true" }))),
      card(link(t("allSettings"), t("allSettingsHelp"), "setting"), link(t("tools"), t("toolsHelp"), "tools")),
      card(link(t("remote"), null, "/remote-screen.html"), link(t("tasks"), null, "/task-manager.html"), link(t("parkingRecord"), t("parkingRecordHelp"), "/parking-record.html"), link(t("terminal"), null, "terminal")),
    ],
  };

  function steeringCards() {
    const steering = state.steering, locked = !parked() || state.busy;
    if (!steering) return steering === null ? [] : [note(t("loading"))];
    if (!steering.supported) return state.vehicle?.brand ? [note(t("steeringHkg"))] : [];
    const option = (name, id) => /^(SteerSpeed|KiaTaco2|LowSpeed|HkgPhase1|KiaTurnIn)/.test(name) || (id === 0 && name !== "CustomSteerMax") ? t(id ? "on" : "off")
      : name === "CustomSteerMax" && id ? String(id) : t(name + "_" + id);
    const row = name => {
      const current = steering.values[name], range = steering.ranges[name];
      if (!range) {
        const ids = steering.choices[name];
        // A value from the full settings page that is not offered here is shown, not lost.
        const all = ids.includes(current) ? ids : [...ids, current];
        return h("div", { class: "tc-setting" }, h("span", {}, t(name)),
          segments(t(name), all.map(id => [id, ids.includes(id) ? option(name, id) : String(id)]), current, (id, label) => void saveSteering(name, id, label), locked));
      }
      const value = state.draft[name] ?? current;
      const step = (label, glyph, by) => h("button", { class: "tc-step", "aria-label": t(name) + " " + t(label), disabled: locked || stepValue(value, by, range) === value,
        onclick: () => { state.draft[name] = stepValue(value, by, range); render(true); } }, glyph);
      return h("div", { class: "tc-row" }, h("span", {}, t(name)), h("div", { class: "tc-stepper" }, step("less", "−", -1), h("output", {}, String(value)), step("more", "+", 1),
        value !== current && action(t("apply"), () => void saveSteering(name, value, String(value)), { primary: true, disabled: locked })));
    };
    return [h("h3", { class: "tc-group" }, t("steering")), note(t("steeringNext"), locked && !state.busy ? "warn" : undefined),
      card(h("div", { class: "tc-row" }, h("span", {}, recommendedTitle(), h("small", {}, t("steerRecommended"))),
        action(t("apply"), () => void openRecommended(STEERING).then(load.advanced), { primary: true, disabled: locked }))),
      ...steeringGroups(steering).map(([group, names]) => card(h("h3", {}, t("steer_" + group)), ...names.map(row),
        ...(group === "servo" ? [steering.blocked && steering.values.Ev6AngleServo > 0 && note(t("servoBlocked_" + steering.blocked), "warn"),
          h("div", { class: "tc-row" }, h("span", {}, t("learnStatus"), h("small", {}, steering.learning || t("learnNone")))),
          h("div", { class: "tc-row" }, h("span", {}, t("learnReset"), h("small", {}, t("learnResetHelp"))), action(t("learnReset"), () => void resetLearning(), { disabled: locked }))] : []),
        ...(group === "torque" && steering.bands && steering.values.SteerSpeedBands ? bandEditor(steering.bands, locked) : []),
        note(t("steerHelp_" + group))))];
  }
  function bandEditor(bands, locked) {
    const values = state.bandDraft || bands.values, row = state.bandRow, last = bands.speeds.length - 1;
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    const speed = (value, i) => i === 0 ? t("bandFirst", { speed: value }) : i === last ? t("bandLast", { speed: value }) : String(value);
    const stepper = (name, size) => {
      const value = values[name][row], range = bands.ranges[name][row];
      const step = (label, glyph, by) => h("button", { class: "tc-step", "aria-label": t("band_" + name) + " " + t(label), disabled: locked || stepValue(value, by, range) === value,
        onclick: () => {
          const next = structuredClone(values);
          next[name][row] = stepValue(value, by, range);
          state.bandDraft = same(next, bands.values) ? null : next;
          render(true);
        } }, glyph);
      return h("div", { class: "tc-row" }, h("span", {}, t("band_" + name), h("small", {}, range.join("–"))), h("div", { class: "tc-stepper" }, step("less", "−", -size), h("output", {}, String(value)), step("more", "+", size)));
    };
    return [h("div", { class: "tc-setting" }, h("span", {}, t("bandTune"), h("small", {}, t("bandUnit"))),
      segments(t("bandTune"), bands.speeds.map((value, i) => [i, speed(value, i)]), row, i => { state.bandRow = i; render(true); })),
      stepper("maximum", 2), stepper("up", 1), stepper("down", 1),
      h("div", { class: "tc-row" }, h("span", {}, state.bandDraft && t("bandDraft")),
        !same(values, bands.defaults) && action(t("bandDefaults"), () => { state.bandDraft = same(bands.values, bands.defaults) ? null : structuredClone(bands.defaults); render(true); }, { disabled: locked }),
        state.bandDraft && action(t("apply"), () => void saveBands(bands), { primary: true, disabled: locked })),
      note(t("bandHelp"))];
  }

  /* ---- actions ---- */
  const parkedReason = error => ({ rollback_incomplete: "rollbackFailed", park_required: "needOff", moving: "needOff", controls_active: "needOff" }[error.message] || "saveFailed");
  async function saveBands(bands) {
    if (!await confirm(t("confirmBands"), t("SteerSpeedBands"))) return;
    const values = JSON.stringify(state.bandDraft) === JSON.stringify(bands.defaults) ? null : state.bandDraft;
    if (await writeSteering({ values }, "/bands")) state.bandDraft = null;
    render(true);
  }
  const writeSteering = async (body, path = "") => {
    let written = false;
    await guarded(async () => {
      try {
        await request("/api/vehicle/steering" + path, { body });
        written = true;
        for (const name of Object.keys(body)) delete state.draft[name];
        toast(t("saved"), "success");
      } catch (error) { toast(t(parkedReason(error)), "error"); }
      await load.advanced();
    });
    return written;
  };
  async function saveSteering(name, value, label) {
    if (await confirm(t("confirmSteering", { name: t(name), value: label }), t(name))) await writeSteering({ [name]: value });
  }
  async function resetLearning() {
    if (await confirm(t("confirmLearnReset"), t("learnReset"))) await writeSteering({ Ev6ServoLearningReset: 1 });
  }
  async function guarded(work) {
    if (state.busy) return;
    state.busy = true;
    render();
    try { await work(); }
    finally { state.busy = false; render(); }
  }
  async function saveHarness(key, value, name, label) {
    if (!await confirm(t("confirmHarness", { name, value: label }), name)) return;
    await guarded(async () => {
      try {
        await request("/api/vehicle/harness", { body: { [key]: value } });
        toast(t("saved"), "success");
      } catch (error) {
        toast(t(parkedReason(error)), "error");
      }
      await loadVehicle();
    });
  }
  const sendProfile = body => guarded(async () => {
    try { await request("/api/vehicle/settings", { body }); toast(t("saved"), "success"); }
    catch (error) { toast(t(error.message === "already_saved" ? "profileSaved" : body.action === "load" ? "profileFailed" : "profilePark"), "error"); }
    await loadVehicle();
  });
  const saveRainbow = value => guarded(async () => {
    try { await request("/api/param_set", { body: { name: "RainbowMode", value: value ? 1 : 0 } }); toast(t("saved"), "success"); }
    catch { toast(t("saveFailed"), "error"); }
    await loadVehicle();
  });
  const saveSwitch = (name, value) => guarded(async () => {
    try { await request("/api/param_set", { body: { name, value: value ? 1 : 0 } }); toast(t("saved"), "success"); }
    catch { toast(t("saveFailed"), "error"); }
    await loadVehicle();
  });
  const saveLight = value => guarded(async () => {
    try { await request("/api/param_set", { body: { name: "DeviceSceneLight", value } }); toast(t("saved"), "success"); }
    catch { toast(t("saveFailed"), "error"); }
    await loadVehicle();
  });
  const saveAssist = (name, value) => guarded(async () => {
    try { await request("/api/param_set", { body: { name, value } }); state.turnDraft = null; toast(t("assistSaved"), "success"); }
    catch { toast(t("saveFailed"), "error"); }
    await loadVehicle();
  });
  const saveLanguage = code => guarded(async () => {
    try {
      await request("/api/param_set", { body: { name: "LanguageSetting", value: code } });
      state.newLanguage = true;
      window.setWebLanguage?.(code);  // the page itself knows fewer languages and then keeps its own
      toast(t("saved"), "success");
    } catch { toast(t("saveFailed"), "error"); }
    await loadVehicle();
  });
  async function changeProfile(name, item, question) {
    if (await confirm(question, t("profiles"), t(name === "load" ? "profileUse" : "profileRemove"))) await sendProfile({ action: name, id: item.id });
  }
  async function nameProfile(item) {
    const name = await window.appPrompt(t("profileName"), { title: t("profiles"), defaultValue: item ? item.name : state.profiles.present.platform.replaceAll("_", " ") });
    if (name?.trim()) await sendProfile(item ? { action: "rename", id: item.id, name } : { action: "save", name });
  }
  async function saveModel(field, value, name) {
    if (!await confirm(t("confirmModel", { name }), t("model"))) return;
    await guarded(async () => {
      try { await request("/api/driving-models/selection", { body: { field, value } }); }
      catch (error) { toast(error.payload?.error || t("modelFailed"), "error"); }
      await load.model();
    });
  }
  async function mapRequest(path, options) {
    const response = await fetch("/api/navigation/offline" + path, { credentials: "same-origin", cache: "no-store", ...options });
    const data = await response.json().catch(() => null);
    if (!data?.stage) throw new Error(String(response.status));
    state.maps = data;
  }
  async function navigationRequest(method) {
    const response = await fetch("/api/navigation/data", { method, credentials: "same-origin", cache: "no-store",
      ...(method === "POST" ? { headers: { "Content-Type": "application/json" }, body: "{}" } : {}) });
    const data = await response.json().catch(() => null);
    if (!data?.stage) throw new Error(String(response.status));
    state.navigation = data;
  }
  async function downloadNavigation() {
    if (!await confirm(t("confirmNav"), t("navData"), t("navDownload"))) return;
    await guarded(() => navigationRequest("POST").catch(() => toast(t("offline"), "error")));
    restart();
  }
  async function cancelNavigation() {
    await navigationRequest("DELETE").catch(() => toast(t("offline"), "error"));
    render();
  }
  async function downloadMap(country, name) {
    if (!await confirm(t("confirmMap", { name }), t("maps"), t("mapDownload"))) return;
    await guarded(() => mapRequest("", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ country }) })
      .catch(() => toast(t("offline"), "error")));
    restart();
  }
  async function cancelMap() {
    await mapRequest("/download", { method: "DELETE" }).catch(() => toast(t("offline"), "error"));
    render();
  }
  // Not guarded: a large file takes minutes, and progress comes from the regular status.
  async function importMap(file, country) {
    state.maps = { ...state.maps, stage: "uploading", received: 0, total: file.size };
    render();
    try { await mapRequest("/upload?country=" + country, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file }); }
    catch { toast(t("map_failed"), "error"); }
    render();
  }
  const setScene = value => guarded(async () => {
    try { await window.setWebSettingByKey("vision_osm_world", value); } catch { toast(t("saveFailed"), "error"); }
  });
  async function checkUpdate(force = true) {
    state.updating = null;
    await guarded(async () => { state.git = await quiet("/api/tools/git_status" + (force ? "?force=1" : "")); });
  }
  // On only when both halves are: download while driving, and restart into it after the ignition is off.
  function automaticUpdates() {
    const read = window.getWebSettingByKey;
    return read ? Number(read("auto_update_git_pull") === true && read("auto_update_reboot") !== "off") : null;
  }
  const saveAutomaticUpdates = on => guarded(async () => {
    try {
      if (on) await window.setWebSettingByKey("auto_update_reboot", "offroad");
      await window.setWebSettingByKey("auto_update_git_pull", Boolean(on));
    } catch { toast(t("saveFailed"), "error"); }
  });
  // The same git pull as in the device tools. It asks nothing and also works with the ignition on.
  async function installUpdate() {
    let installed = false;
    await guarded(async () => {
      state.updating = { active: true };
      render();
      try {
        const { job_id: id } = await request("/api/tools/start", { body: { action: "git_pull" } });
        let job, misses = 0;
        do {
          await new Promise(resolve => setTimeout(resolve, 700));
          try { job = await request("/api/tools/job?id=" + encodeURIComponent(id)); misses = 0; }
          // A finished but failed job also answers ok:false. Only a lost connection is retried.
          catch (error) { if (error.payload?.done) job = error.payload; else if (++misses > 20) throw error; }
          state.updating = { active: true, percent: job?.progress > 0 ? Math.min(100, Math.round(job.progress)) : null };
          render();
        } while (!job?.done);
        const result = job.result || job;
        if (result.ok === false) throw new Error(result.error || job.error || "");
        installed = true;
      } catch (error) {
        state.updating = { failed: true, message: [t("updateFailed"), error.message].filter(Boolean).join("：") };
      }
      state.git = await quiet("/api/tools/git_status?force=1");
      if (installed) await loadVehicle();
      if (installed) state.updating = { message: t(!restartable() && window.getWebSettingByKey?.("auto_update_reboot") !== "off" ? "updatedLater" : "updated") };
    });
    if (installed) await restartDevice(t("restartNow"));
  }
  const powerTime = () => state.values.MaxTimeOffroadMin == null ? null : Number(state.values.MaxTimeOffroadMin);
  async function savePower(minutes) {
    if (!minutes && !await confirm(t("confirmPowerNow"), t("autoPower"))) return;
    await guarded(async () => {
      try { await request("/api/param_set", { body: { name: "MaxTimeOffroadMin", value: minutes } }); toast(t("powerSaved")); }
      catch { toast(t("saveFailed"), "error"); }
      await loadVehicle();
    });
  }
  const powerButton = () => action(t("powerOff"), async () => {
    if (!parked() || !await confirm(t("confirmPowerOff"), t("powerOff"), t("powerOff"))) return;
    await guarded(async () => {
      try { await request("/api/poweroff", { body: {} }); toast(t("poweringOff")); }
      catch (error) { toast(error.message, "error"); }
    });
  }, { disabled: !parked() || state.busy });
  async function restartDevice(question) {
    if (!restartable() || !await confirm(question, t("restart"), t("restart"))) return;
    await guarded(async () => {
      try { await request("/api/reboot", { body: {} }); toast(t("restarting")); }
      catch (error) { toast(error.payload?.error_code === "PARK_REQUIRED" ? t("restartNeedsPark") : error.message, "error"); }
    });
  }
  const restartButton = () => action(t("restart"), () => restartDevice(t("confirmRestart")), { disabled: !restartable() || state.busy });

  /* ---- data, only while the page is visible ---- */
  async function loadVehicle() {
    const version = generation, signal = controller?.signal;
    const [vehicle, profiles, params] = await Promise.all([quiet("/api/vehicle/summary", signal), quiet("/api/vehicle/settings", signal),
      quiet("/api/params_bulk?names=CarName,CarSelected3,GitBranch,GitCommit,GitCommitDate,Version,DeviceType,MaxTimeOffroadMin,LanguageSetting,RoadEdgeLaneChange,SunnyLaneTurn,SunnyLaneTurnKph,RainbowMode,ShowSurroundings,SuggestLaneChange,GiveWayBeside,DeviceSceneLight,SunnyVisionCurve,SunnyMapCurve", signal)]);
    if (version !== generation) return;
    state.vehicle = vehicle;
    state.profiles = profiles;
    if (params?.values) state.values = params.values;
    lastVehicle = Date.now();
  }
  const load = {
    async advanced() {
      const steering = await quiet("/api/vehicle/steering", controller?.signal);
      state.steering = steering;
    },
    async model() {
      const version = generation, signal = controller?.signal;
      const [status, catalog] = await Promise.all([quiet("/api/egpu/model", signal), state.models ? null : quiet("/api/driving-models/catalog", signal)]);
      if (version !== generation) return;
      state.library = status?.library ?? null;
      if (!state.models) state.models = catalog?.models?.length ? catalog.models : undefined;
    },
    async maps() {
      const version = generation, signal = controller?.signal;
      const [maps, navigation] = await Promise.all([quiet("/api/navigation/offline", signal), quiet("/api/navigation/data", signal)]);
      if (version !== generation) return;
      state.maps = maps;
      state.navigation = navigation;
    },
    async software() {
      const version = generation;
      if (state.git) return;
      const git = await quiet("/api/tools/git_status", controller?.signal);
      if (version === generation) state.git = git;
    },
    async diagnostics() {
      const version = generation, signal = controller?.signal;
      const [info, resources, report] = await Promise.all([quiet("/api/vehicle/info", signal), quiet("/api/tools/resources", signal), quiet("/api/device/diagnostics", signal)]);
      if (version !== generation) return;
      state.info = info;
      state.resources = resources;
      state.checks = Array.isArray(report?.checks) ? report.checks : null;
    },
  };
  async function tick() {
    clearTimeout(timer);
    if (!active) return;
    const version = generation, section = shown();
    const deadline = setTimeout(() => controller?.abort(), 8000);
    await Promise.all([Date.now() - lastVehicle > 4500 ? loadVehicle() : null, load[section]?.()]);
    clearTimeout(deadline);
    if (version !== generation || !active) return;
    if (controller.signal.aborted) controller = new AbortController();
    render();
    timer = setTimeout(tick, INTERVAL[section] || 5000);
  }
  function restart() {
    generation++;
    controller?.abort();
    controller = new AbortController();
    void tick();
  }

  /* ---- rendering ---- */
  const shown = () => state.section || (media.matches ? "car" : null);
  const identity = () => String(resolveVehicleSkin(state.values).identity || "").replaceAll("_", " ");
  function paintCar() {
    vehicleView.update(homeVehicle(state.values, window.getWebSettingByKey, key => {
      try { return localStorage.getItem(key); } catch { return null; }
    }));
  }
  function changed(name, value) {
    const signature = JSON.stringify(value);
    if (signatures.get(name) === signature) return false;
    signatures.set(name, signature);
    return true;
  }
  function render(force = false) {
    const section = shown(), v = state.vehicle;
    root.dataset.section = state.section || "";
    for (const [name, button] of buttons) {
      if (name === section) button.setAttribute("aria-current", "true"); else button.removeAttribute("aria-current");
    }
    buttons.get("car").lastChild.hidden = v?.harness !== "mismatch";
    buttons.get("software").lastChild.hidden = !updateState(state.git).count;
    paintCar();
    canvas.setAttribute("aria-label", t("vehicleModel"));
    carName.textContent = identity() || t("noCar");
    carState.textContent = v === undefined ? t("loading") : v === null ? t("offline") : t(v.offroad ? "parked" : "driving");
    carState.dataset.tone = v ? (v.offroad ? "" : "good") : "";
    if (!section) return;
    title.textContent = t(section);
    const inputs = { car: [v, state.values, state.profiles], model: [v?.offroad, state.values.RoadEdgeLaneChange, state.values.SunnyLaneTurn, state.values.SunnyLaneTurnKph, state.library?.selector && { ...state.library.selector, runtime: null }, state.models?.length, state.library === null],
      maps: [state.maps, state.navigation, state.country, window.getWebSettingByKey?.("vision_osm_world"), state.values.SunnyVisionCurve, state.values.SunnyMapCurve], screen: [state.values?.DeviceType, state.values?.RainbowMode, state.values?.SuggestLaneChange, state.values?.GiveWayBeside, state.values?.DeviceSceneLight], software: [v, state.values, state.git, state.updating, automaticUpdates()], diagnostics: [state.info, state.resources, state.checks], advanced: [v?.offroad, v?.brand, state.steering, state.draft, state.bandDraft, state.bandRow] }[section];
    if (!changed("pane", [section, state.busy, document.documentElement.lang, window.LANG, inputs]) && !force) return;
    // Polling must not take the focus, search text or scroll position away.
    const focus = body.contains(document.activeElement) ? [...body.querySelectorAll("button,a,input,select,summary")].indexOf(document.activeElement) : -1;
    const list = body.querySelector(".tc-models")?.scrollTop, opened = [...body.querySelectorAll("details")].map(item => item.open);
    body.replaceChildren(...draw[section]().filter(Boolean));
    body.querySelectorAll("details").forEach((item, i) => { item.open = Boolean(opened[i]); });
    if (list && body.querySelector(".tc-models")) body.querySelector(".tc-models").scrollTop = list;
    if (focus >= 0) body.querySelectorAll("button,a,input,select,summary")[focus]?.focus({ preventScroll: true });
  }
  function refresh() {
    for (const [name, button] of buttons) button.label.textContent = t(name);
    for (const [name, label] of dockItems) label.textContent = t(name);
    rail.setAttribute("aria-label", t("controls"));
    back.setAttribute("aria-label", t("back"));
    themeButton.replaceChildren(icon(document.documentElement.dataset.managerTheme === "dark" ? "sun" : "moon"));
    themeButton.setAttribute("aria-label", t("theme"));
    render(true);
  }

  /* ---- navigation: a phone section is a history entry, so the browser's Back returns to the list ---- */
  function show(section, focus = false) {
    state.section = NAMES.has(section) ? section : null;
    signatures.delete("pane");
    page.querySelector(".tc-pane").scrollTop = 0;
    render(true);
    if (focus && !media.matches) (state.section ? title : rail.firstChild).focus({ preventScroll: true });
    if (active) restart();
  }
  function open(section) {
    if (section === shown()) return;
    const entry = { page: "overview", consoleSection: section };
    if (media.matches || state.section) history.replaceState({ ...entry, consolePushed: history.state?.consolePushed }, "");
    else history.pushState({ ...entry, consolePushed: true }, "");
    show(section, true);
  }
  function close() {
    if (state.section && !media.matches) goBack();
    else page.querySelector(".tc-pane").scrollTop = 0;
  }
  function goBack() {
    if (history.state?.consolePushed) history.back();
    else { history.replaceState({ page: "overview" }, ""); show(null, true); }
  }
  window.addEventListener("popstate", event => {
    if (event.state?.page !== "overview") return;
    // The page controller restores the page first and rewrites its entry.
    setTimeout(() => {
      history.replaceState(event.state, "");
      show(event.state.consoleSection || null, true);
    });
  });

  function sync() {
    const visible = !document.hidden && document.documentElement.dataset.page === "overview";
    if (visible === active) return;
    active = visible;
    if (visible) { lastVehicle = 0; refresh(); restart(); }
    else { generation++; clearTimeout(timer); controller?.abort(); }
  }
  media.addEventListener("change", () => { signatures.delete("pane"); render(true); if (active) restart(); });
  document.addEventListener("visibilitychange", sync);
  window.addEventListener("carrot:pagechange", sync);
  window.addEventListener("pageshow", sync);
  refresh();
  sync();
  return { refresh, open };
}
