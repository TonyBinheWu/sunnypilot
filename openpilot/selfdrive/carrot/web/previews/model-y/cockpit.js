import { createMapAttribution, createPreviewMap } from "./map/map.js";
import { createParkingView } from "./vehicle/parking-view.js";
import { createLampPreview, lampPanel } from "./vehicle/lamp-preview.js";

const $ = (selector) => document.querySelector(selector);
const icons = {
  moon: '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5Z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>',
  expand: '<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/>',
  collapse: '<path d="M3 8h5V3m8 0v5h5M8 21v-5H3m18 0h-5v5"/>',
  trip: '<circle cx="5" cy="18" r="2"/><circle cx="19" cy="6" r="2"/><path d="M7 18h6a3 3 0 0 0 0-6h-2a3 3 0 0 1 0-6h6"/>',
  right: '<path d="m9 5 7 7-7 7"/>',
  back: '<path d="m15 5-7 7 7 7"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
  compass: '<path d="m12 2 5 17-5-3-5 3z" fill="currentColor" stroke="none"/>',
  plus: '<path d="M12 4v16M4 12h16"/>', minus: '<path d="M4 12h16"/>',
  locate: '<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2" fill="currentColor"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3"/>',
  navigate: '<path d="m12 3 8 17-8-4-8 4Z" fill="currentColor" stroke="none"/>',
  stop: '<rect x="5" y="5" width="14" height="14" rx="3" fill="currentColor" stroke="none"/>',
  car: '<path d="m3.5 11.4 2.1-5A2.4 2.4 0 0 1 7.8 5h8.4a2.4 2.4 0 0 1 2.2 1.4l2.1 5M4 10.5h16l1 2V18H3v-5.5ZM5 18v2m14-2v2M6 14h2m8 0h2"/>',
  map: '<path d="m2.5 6 6-3 7 3 6-3v15l-6 3-7-3-6 3zM8.5 3v15m7-12v15"/>',
  road: '<path d="m3 21 6-18m12 18L15 3M12 4v3m0 4v3m0 4v3"/>',
  video: '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="m10 9 5 3-5 3z" fill="currentColor" stroke="none"/>',
  apps: '<rect x="3.5" y="3.5" width="7" height="7" rx="1.8"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.8"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.8"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.8"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  pin: '<path d="M19 9c0 5-7 12-7 12S5 14 5 9a7 7 0 1 1 14 0Z"/><circle cx="12" cy="9" r="2"/>',
  settings: '<path d="M3 6h18M3 12h18M3 18h18"/><circle cx="8" cy="6" r="2" fill="var(--paper)"/><circle cx="15" cy="12" r="2" fill="var(--paper)"/><circle cx="9" cy="18" r="2" fill="var(--paper)"/>',
  device: '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/>',
  tools: '<path d="M21 5.5a5 5 0 0 1-6 6L6.5 20a2.1 2.1 0 0 1-3-3L12 8.5a5 5 0 0 1 6-6l-3 3 .5 2 2 .5z"/>',
  battery: '<rect x="2" y="6" width="18" height="12" rx="2"/><path d="M22 10v4M6 10v4m3-4v4m3-4v4"/>',
  headlamp: '<path d="M13 5a7 7 0 0 1 0 14c-2-3-2-11 0-14ZM3 8l5-2m-5 7 5-2m-5 7 5-2"/>',
};
function icon(name) {
  return '<svg class="icon" aria-hidden="true" viewBox="0 0 24 24">' + icons[name] + '</svg>';
}
document.querySelectorAll("[data-icon]").forEach(node => { node.outerHTML = icon(node.dataset.icon); });

const places = [
  {id:"101", name:"台北 101", address:"信義區 · 信義路五段"},
  {id:"memorial", name:"國父紀念館", address:"信義區 · 仁愛路四段"},
  {id:"park", name:"大安森林公園", address:"大安區 · 新生南路二段"},
];
let selected = places[0], progress = 0, timer = null, started = null;
let theme = "light";
try { if (localStorage.getItem("carrot-model-y-preview-theme") === "dark") theme = "dark"; } catch {}
const mapPane = $("#map");
let map = null, camera = null, backdropCredit = null;
function onRouteSelect(choice) {
  const place = places.find(p => p.id === (typeof choice === "string" ? choice : choice?.id));
  if (place && place !== selected) choosePlace(place);
}
function setBackdrop() {
  if (map || document.hidden || !pageShown || backdropCredit?.dataset.theme === theme) return;
  const image = theme === "dark"
    ? new URL("./map/xinyi-dark.webp", import.meta.url)
    : new URL("./map/xinyi-light.webp", import.meta.url);
  mapPane.style.backgroundImage = 'url("' + image + '")';
  backdropCredit?.remove();
  backdropCredit = createMapAttribution(theme);
  backdropCredit.dataset.theme = theme;
  mapPane.append(backdropCredit);
}
function openMap() {
  if (map || document.hidden || !pageShown) return;
  backdropCredit?.remove();
  backdropCredit = null;
  mapPane.style.backgroundImage = "";
  map = createPreviewMap(mapPane, {theme, camera, routeId:selected.id, onRouteSelect});
  if (progress) map.setProgress(progress);
  routeView();
}
function releaseMap() {
  if (map) {
    camera = map.getCamera();
    map.destroy();
    map = null;
  }
  backdropCredit?.remove();
  backdropCredit = null;
  mapPane.style.backgroundImage = "";
}
const sheet = $("#sheet"), sheetBody = $("#sheet-body");
const dock = document.querySelector(".dock");
const panels = [];
let panelOwner = null;
const carCanvas = $("#parked-car"), parking = createParkingView(carCanvas);
let vehicleState = {};
const vehicleLamps = createLampPreview(parking, displayVehicle);

function displayVehicle(state) {
  const {live,gear,speed,mode,sourceLabel}=state;
  vehicleState=state;
  if (live && started !== null) stopRoute(0);
  const gearName=({P:"停車檔",D:"前進檔",R:"倒車檔",N:"空檔"})[gear] || gear || "檔位未知";
  const gears=$(".gears");
  if (gears.dataset.gear !== (gear||"unknown")) {
    gears.dataset.gear=gear||"unknown";
    const labels=["P","R","N","D"];
    if (gear && !labels.includes(gear)) labels.push(gear);
    gears.replaceChildren(...labels.map(label=>{
      const node=document.createElement(label===gear ? "b" : "span"); node.textContent=label; return node;
    }));
    gears.setAttribute("aria-label",gearName);
  }
  setText($(".speed strong"),speed===null ? "—" : String(speed));
  setText($("#car-caption"),mode==="park" ? "P 檔 · 拖曳旋轉" : mode==="unknown" ? "等待有效車況" : gearName);
  setText($("#source-indicator"),sourceLabel);
  $(".power").hidden=live; $(".trip-tile").hidden=live;
  $(".destination").hidden=live;
  $('button.map-search').hidden=live;
  $("#demo-map-label").hidden=!live;
  $('button[data-action="route"]').disabled=live;
  if ($("#panel-gear")) setText($("#panel-gear"),gear ? gear+" · "+gearName : "未知");
}

function selectDock(action) {
  for (const button of dock.querySelectorAll("button")) {
    if (action === button.dataset.action) button.setAttribute("aria-current","page");
    else button.removeAttribute("aria-current");
  }
}
function applyTheme(value) {
  theme = value;
  document.documentElement.dataset.theme = value;
  const toggle = $('button[data-action="theme"]');
  toggle.innerHTML = icon(value === "light" ? "moon" : "sun");
  toggle.setAttribute("aria-label", value === "light" ? "切換至深色外觀" : "切換至淺色外觀");
  if (map) map.setTheme(value);
  else if (backdropCredit) setBackdrop();
  parking.setTheme(value);
  try { localStorage.setItem("carrot-model-y-preview-theme",value); } catch {}
}
applyTheme(theme);
const nowClock = new Intl.DateTimeFormat("zh-TW",{timeZone:"Asia/Taipei",hour:"2-digit",minute:"2-digit",hourCycle:"h23"});
const nowDate = new Intl.DateTimeFormat("zh-TW",{timeZone:"Asia/Taipei",month:"long",day:"numeric",weekday:"short"});
function refreshTime() {
  const date = new Date();
  $("#clock").textContent = nowClock.format(date); $("#date").textContent = nowDate.format(date);
  $("#clock").dateTime = date.toISOString();
}
let clockTimer = null;

function setText(node, text) { if (node.textContent !== text) node.textContent = text; }
function routeView() {
  const active = started !== null;
  vehicleLamps.setDriving(active);
  if (!map) return;
  const route = map.getRoute();
  const label = active ? "模擬導航中" : progress === 1 ? "已抵達" : "路線預覽";
  setText($("#route-label"), active ? label + " · " + selected.name : label);
  setText($("#destination-name"), active && route.instruction ? route.turnMeters + " 公尺 " + route.instruction : selected.name);
  setText($("#route-stats"), route.remainingMinutes + " 分鐘 · " + (route.remainingMeters/1000).toFixed(1) + " 公里");
  const action = $('button[data-action="route"]');
  if (action.dataset.running === String(active)) return;
  action.dataset.running = String(active);
  action.innerHTML = icon(active ? "stop" : "navigate") + "<span>" + (active ? "結束模擬" : "模擬導航") + "</span>";
}
function stopRoute(position) {
  clearInterval(timer);
  timer = null; started = null; progress = position; map?.setProgress(progress); routeView();
}
function tickRoute() {
  progress = Math.min(1,(performance.now()-started)/40000);
  if (progress === 1) stopRoute(1);
  else { map?.setProgress(progress); routeView(); }
}
function runRoute() {
  if (started !== null) { stopRoute(0); return; }
  progress = 0; started = performance.now(); map.recenter(); map.setProgress(0);
  timer = setInterval(tickRoute,500);
  routeView();
}
function choosePlace(place) {
  selected = place;
  stopRoute(0); map?.setRoute(place.id); map?.recenter(); routeView();
}
function listButton(action, title, graphic, detail="") {
  return '<button class="list-button" data-action="'+action+'">'+icon(graphic)+'<span><strong>'+title+'</strong>'+
    (detail ? '<small>'+detail+'</small>' : '')+'</span>'+icon("right")+'</button>';
}
function row(label, val) { return '<div class="data-row"><span>'+label+'</span><strong>'+val+'</strong></div>'; }
function note(content) { return '<p class="sheet-note">'+content+'</p>'; }
function placeResults(query="") {
  const q = query.trim().toLowerCase().replaceAll("臺","台").replaceAll(" ","");
  const matching = places.filter(p => (p.name+p.address).toLowerCase().replaceAll(" ","").includes(q));
  $("#places").innerHTML = matching.map(p => listButton("place-"+p.id,p.name,"pin",p.address)).join("") || note("沒有符合的示範地點");
}
const views = {
  search: ["搜尋目的地", () => '<input id="search-field" class="field" type="search" enterkeyhint="search" placeholder="搜尋地點或行政區" aria-label="搜尋地點或行政區"><div id="places"></div>'],
  vehicle: ["車輛", () => row("示範車型","Kia EV6")+row("檔位",'<span id="panel-gear">'+(vehicleState.gear||"未知")+'</span>')+
    (vehicleLamps.isLive ? "" : row("示範電量","78%")+row("預估續航","342 km")+listButton("trip-details","本次行程","trip"))+
    listButton("lamps","車燈與環視","headlamp")+
    '<p class="model-credit">EV6 車模由 <a href="https://sketchfab.com/3d-models/2022-kia-ev6-gt-line-e14126e97cd14ad3a991fd32f5ec878b" target="_blank" rel="noopener noreferrer">Nazh Design</a> 製作，採 <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener noreferrer">CC BY 4.0</a> 授權，預覽已調整材質與燈組。</p>'],
  lamps: ["車燈與環視", lampPanel],
  "trip-details": ["本次行程", () => vehicleLamps.isLive ? note("車燈連線只提供即時車況。") :
    row("行駛距離","12.6 km")+row("行駛時間","26 分鐘")+row("平均速度","29 km/h")],
  logs: ["行車紀錄", () => vehicleLamps.isLive ? note("請從原本車機頁面的「行車紀錄」查看這台車的錄影。") :
    listButton("trip-details","信義區行程","trip","示範行程 · 12.6 km · 26 分鐘")],
  vision: ["駕駛視覺", () => '<img class="scene-still" src="vehicle/native-scene.webp" alt="C4 原生動態 3D 示範影格">'+note("C4 原生駕駛畫面 · 合成示範影格")],
  apps: ["應用程式", () => listButton("vehicle","車況","car")+listButton("search",vehicleLamps.isLive ? "搜尋示範地點" : "導航搜尋","map")+listButton("vision","駕駛視覺","road")+
    listButton("logs","行車紀錄","video")+listButton("settings","顯示設定","settings")+listButton("tools","裝置與工具","tools")],
  settings: ["顯示設定", () => listButton("sheet-theme","外觀","sun",theme === "light" ? "目前為淺色 · 點選切換深色" : "目前為深色 · 點選切換淺色")+
    (document.fullscreenEnabled ? listButton("fullscreen","全螢幕","expand",document.fullscreenElement ? "離開全螢幕" : "進入全螢幕") : "")],
  tools: ["裝置與工具", () => vehicleLamps.isLive ? row("連線狀態",vehicleState.sourceLabel) :
    row("連線狀態","離線預覽")+row("示範裝置","comma four")+row("分支","carrot-wip")+row("外接 GPU","未連線")],
};
function showPanel(name, push=true) {
  if (!views[name]) return;
  if (!sheet.open) {
    panelOwner = document.activeElement;
    sheet.showModal();
  }
  if (push && panels.at(-1) !== name) panels.push(name);
  $("#sheet-title").textContent = views[name][0];
  sheet.dataset.panel = name;
  $('button[data-action="back"]').hidden = panels.length < 2;
  restoreCar();
  sheetBody.innerHTML = views[name][1](); sheet.scrollTop = 0;
  if (name==="lamps") {
    $("#lamp-mount").append(carCanvas);
    parking.relocated();
    vehicleLamps.bindPanel();
    if (map) releaseMap();
    setBackdrop();
  }
  const nav = ["vehicle","vision","logs","apps"].includes(name) ? name :
    name === "search" ? "map" : ["settings","tools"].includes(name) ? "apps" : "vehicle";
  selectDock(nav);
  if (name === "search") { placeResults(); $("#search-field").focus(); }
  else if (push) $('button[data-action="close"]').focus({preventScroll:true});
}
function restoreCar() {
  if (carCanvas.parentElement !== $("#car-mount")) { $("#car-mount").append(carCanvas); parking.relocated(); }
}
function dismiss() {
  panels.length = 0;
  if (sheet.open) sheet.close();
}
function back() {
  if (panels.length > 1) { panels.pop(); showPanel(panels.at(-1),false); $('button[data-action="close"]').focus(); }
  else dismiss();
}
sheet.addEventListener("close", () => {
  if (sheet.open) return;
  restoreCar();
  sheetBody.replaceChildren();
  openMap();
  panels.length = 0; selectDock("map");
  if (panelOwner?.isConnected) panelOwner.focus({preventScroll:true});
  panelOwner = null;
});
sheet.addEventListener("cancel",e => { e.preventDefault(); back(); });
sheet.addEventListener("click",e => {
  if (e.target !== sheet) return;
  const r=sheet.getBoundingClientRect();
  if (e.clientX<r.left || e.clientX>r.right || e.clientY<r.top || e.clientY>r.bottom) dismiss();
});
document.addEventListener("input", e => { if (e.target.id === "search-field") placeResults(e.target.value); });
document.addEventListener("keydown", e => {
  if (e.target.id === "search-field" && e.key === "Enter") { e.preventDefault(); $("#places button")?.click(); }
});
let noticeTimer;
function notice(message) {
  const n=$("#notice"); n.textContent=message; n.hidden=false;
  clearTimeout(noticeTimer); noticeTimer=setTimeout(() => { n.hidden=true; },2200);
}
async function fullscreen() {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  } catch { notice("此瀏覽器無法進入全螢幕"); }
}
document.addEventListener("fullscreenchange", () => {
  const b=$(".bar .full"); b.innerHTML=icon(document.fullscreenElement ? "collapse" : "expand");
  b.setAttribute("aria-label",document.fullscreenElement ? "離開全螢幕" : "進入全螢幕");
  if (panels.at(-1)==="settings") showPanel("settings",false);
});
if (!document.fullscreenEnabled) $(".bar .full").hidden = true;
document.addEventListener("click", e => {
  const btn=e.target.closest("button[data-action]");
  if (!btn) return;
  const action=btn.dataset.action;
  if (views[action]) { showPanel(action); return; }
  if (action.startsWith("demo-")) { vehicleLamps.demoAction(action.slice(5)); return; }
  if (action.startsWith("place-")) {
    const place=places.find(p=>p.id===action.slice(6));
    if (place) { choosePlace(place); dismiss(); }
    return;
  }
  switch (action) {
    case "map": dismiss(); openMap(); map?.recenter(); break;
    case "close": dismiss(); break;
    case "back": back(); break;
    case "show-front": case "show-rear": parking.preset(action.slice(5)); break;
    case "theme": case "sheet-theme":
      applyTheme(theme==="light" ? "dark" : "light");
      if (action==="sheet-theme") showPanel("settings",false);
      break;
    case "route": runRoute(); break;
    case "recenter": map.recenter(); break;
    case "zoom-in": map.zoomBy(1); break;
    case "zoom-out": map.zoomBy(-1); break;
    case "fullscreen": fullscreen(); break;
  }
});
const entry = new URLSearchParams(location.search).get("from");
let pageShown = true, foreground = null;
if (["web", "cockpit"].includes(entry) && ["http:", "https:"].includes(location.protocol)) {
  const returnLink = $("#device-return");
  const previous = document.referrer ? new URL(document.referrer) : null;
  const fromDevice = previous?.origin === location.origin;
  const fromCockpit = entry === "cockpit" || (fromDevice && previous.searchParams.get("cockpit_embed") === "1");
  if(fromCockpit){
    document.documentElement.classList.add('ccnc-preview');
    if(window.parent!==window && fromDevice){
      const shell=window.parent.document.body;
      document.documentElement.dataset.theme=shell.classList.contains('night')?'dark':'light';
      document.documentElement.classList.add('ccnc-embedded');
    }
  }
  returnLink.href = fromCockpit ? "/cockpit" : "/";
  const returnLabel = fromCockpit ? "返回座艙" : "返回車機總覽";
  returnLink.title = returnLabel;
  returnLink.setAttribute("aria-label", returnLabel);
  returnLink.hidden = false;
  $(".brand img").hidden = true;
  if (fromDevice && history.length > 1) {
    returnLink.addEventListener("click", event => { event.preventDefault(); history.back(); });
  }
  vehicleLamps.readCurrentDevice();
  showPanel("lamps");
}
function updateVisibility() {
  const visible = pageShown && !document.hidden;
  if (foreground === visible) return;
  foreground = visible;
  if (visible) {
    refreshTime();
    clockTimer = setInterval(refreshTime, 15000);
    if (sheet.open && panels.at(-1) === "lamps") setBackdrop();
    else openMap();
    if (started !== null) {
      tickRoute();
      if (started !== null) timer = setInterval(tickRoute, 500);
    }
    vehicleLamps.resume();
  } else {
    clearInterval(clockTimer);
    clearInterval(timer);
    timer = clockTimer = null;
    vehicleLamps.suspend();
    releaseMap();
  }
}
window.addEventListener("pagehide", () => { pageShown = false; updateVisibility(); });
window.addEventListener("pageshow", () => { pageShown = true; updateVisibility(); });
document.addEventListener("visibilitychange", updateVisibility);
updateVisibility();
