import { el, setText } from './dom.js';
import { createLiveYolo } from '../live_yolo.js';

const storageKey = 'carrot.cockpit.live.overlays.v1';
const paths = {default:'預設道路', rainbow:'彩虹道路', gravel:'碎石道路'};

function readOptions(target) {
  let saved;
  try { saved = JSON.parse(target.localStorage.getItem(storageKey)); } catch {}
  return {
    lead: saved?.lead !== false,
    yolo: saved?.yolo === true,
    path: typeof saved?.path === 'string' && Object.hasOwn(paths, saved.path) ? saved.path :
      target.CarrotWebSettingsState?.vision_rainbow_lane === true ? 'rainbow' : 'default',
  };
}

export function createLiveOptions(doc, target, button) {
  const toggle = button(null, () => show(panel.hidden));
  toggle.className = 'clive-options-toggle';
  setText(toggle, '顯示設定');
  const panel = el(doc, 'section', {class:'clive-options', attrs:{'aria-label':'顯示設定'}});
  const close = button(null, () => show(false), panel);
  setText(close, '完成');
  panel.appendChild(el(doc, 'strong', {text:'顯示設定'}));
  const lead = button(null, () => change('lead', !prefs.lead), panel);
  const yolo = button(null, () => change('yolo', !prefs.yolo), panel);
  const status = el(doc, 'small');
  panel.append(status, el(doc, 'strong', {text:'行駛路徑'}));
  const choices = el(doc, 'div', {class:'clive-paths'});
  const buttons = Object.entries(paths).map(([id, label]) => {
    const item = button(null, () => change('path', id), choices);
    setText(item, label);
    return [id, item];
  });
  panel.appendChild(choices);
  const stream = createLiveYolo(doc, target, value => setText(status, value));
  let prefs;
  function show(open) {
    panel.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
  }
  function change(key, value) {
    prefs[key] = value;
    try { target.localStorage.setItem(storageKey, JSON.stringify(prefs)); } catch {}
    paint();
    if (target.CustomEvent) target.dispatchEvent(new target.CustomEvent('carrot:render-request',
      {detail:{force:true, overlayDirty:true, hudDirty:false}}));
  }
  function paint() {
    for (const [node, label, on] of [[lead,'前車目標框',prefs.lead],[yolo,'周遭物件框',prefs.yolo]]) {
      node.setAttribute('aria-pressed', String(on));
      setText(node, label + (on ? '　開' : '　關'));
    }
    for (const [id, item] of buttons) item.setAttribute('aria-pressed', String(id === prefs.path));
    if (!prefs.yolo) setText(status, '使用車機 YOLO，僅顯示同步的前鏡頭物件');
    stream.update(prefs.yolo);
  }
  function update(active) {
    toggle.hidden = !active;
    if (!active) {
      show(false);
      stream.stop();
      if (prefs && target.CarrotCockpitLiveOptions === prefs) delete target.CarrotCockpitLiveOptions;
      return;
    }
    if (!prefs) prefs = readOptions(target);
    if (target.CarrotCockpitLiveOptions !== prefs) {
      target.CarrotCockpitLiveOptions = prefs;
      paint();
    } else stream.update(prefs.yolo);
  }
  update(false);
  return {panel, update, close:() => show(false)};
}

export const LIVE_OPTIONS_CSS = `
.clive-rail .clive-options-toggle{order:-1;color:#7befdc;border-color:#58d9c282}
.clive-options{position:absolute;top:8px;left:126px;width:min(340px,calc(100% - 134px));max-height:calc(100% - 16px);box-sizing:border-box;overflow:auto;pointer-events:auto;z-index:3;color:#fff;background:#0a151f;border:1px solid #ffffff35;border-radius:12px;padding:12px;box-shadow:0 4px 24px #0005}
.clive-options[hidden]{display:none}
.clive-options strong{display:block;line-height:44px;font-size:16px}
.clive-options small{display:block;margin-top:8px;color:#b5cbd5;font-size:12px;line-height:1.4}
.clive-options button{min-height:44px;padding:6px 2px;border-radius:7px;cursor:pointer;touch-action:manipulation;color:#eef5ff;background:#ffffff0e;border:1px solid #ffffff30;font:600 14px system-ui}
.clive-options button[aria-pressed=true]{color:#8affea;background:#153f3c;border-color:#58deca}
.clive-options>button:first-child{float:right;width:64px}
.clive-options>button:not(:first-child){width:100%;margin-top:6px}
.clive-paths{display:grid;grid-template-columns:repeat(3,1fr);gap:6px}
@media(max-width:660px){.clive-options{left:88px;width:calc(100% - 94px);padding:8px}.clive-options button{font-size:12px}}
@container chud (max-height:290px){
  .clive-options{padding:6px;top:4px;max-height:calc(100% - 8px)}
  .clive-options strong{line-height:38px;font-size:14px}
  .clive-options button{min-height:38px}
  .clive-options small{margin-top:4px}
}
.clive-yolo{overflow:hidden;pointer-events:none}
.clive-yolo-box{position:absolute;box-sizing:border-box;border:3px solid #58f2dd;border-radius:6px;box-shadow:0 0 0 1px #001820aa,inset 0 0 0 1px #00182088}
.clive-yolo-small{border-color:#ffd35b}
`;
