import { el, setText } from './dom.js';
import { createLiveYolo } from '../live_yolo.js';

const storageKey = 'carrot.cockpit.live.overlays.v1';
const paths = {default:'預設道路', rainbow:'彩虹道路', gravel:'碎石道路'};

const cameraTones = {original:'C4 原始', bright:'C3X 明亮'};
const instruments = {c3x:'C3X', c4:'C4', scifi:'科幻'};

function readOptions(target) {
  let saved;
  try { saved = JSON.parse(target.localStorage.getItem(storageKey)); } catch {}
  // The cockpit's plain camera view: the path, the lanes and the lead, without boxes around everything else.
  const plain = target.document?.body?.dataset?.cabLive === 'true';
  return {
    ...(plain ? {steering: true} : {}),
    cameraTone: saved?.cameraTone === 'bright' ? 'bright' : 'original',
    instruments: typeof saved?.instruments === 'string' && Object.hasOwn(instruments, saved.instruments) ? saved.instruments : 'scifi',
    lead: plain || saved?.lead !== false,
    // Subscribe to already-produced boxes, but keep CPU inference opt-in.
    yolo: !plain && saved?.yolo !== false,
    path: typeof saved?.path === 'string' && Object.hasOwn(paths, saved.path) ? saved.path :
      target.CarrotWebSettingsState?.vision_rainbow_lane === true ? 'rainbow' : 'default',
  };
}

export function createLiveOptions(doc, target, button, applyInstruments) {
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
  panel.appendChild(status);
  const detectionKey='vision_object_detection';
  const detection=button(null,async()=>{
    if(detection.disabled||!prefs?.yolo||target.CarrotCockpitLiveOptions!==prefs)return;
    const enable=target.CarrotWebSettingsState?.[detectionKey]!==true;
    saving=true;
    syncDetection();
    try{
      await target.setWebSettingByKey(detectionKey,enable);
      if(target.CarrotWebSettingsState?.[detectionKey]!==enable)throw Error();
      setText(feedback,'');
    }catch{setText(feedback,'辨識設定未確認，請檢查連線後重試。');}
    finally{
      saving=false;
      syncDetection();
      if(target.CarrotCockpitLiveOptions===prefs)stream.update(prefs.yolo);
    }
  },panel);
  const feedback=el(doc,'small',{attrs:{role:'status'}});
  const roadStatus=el(doc,'small',{class:'clive-road-status'});
  const hint=el(doc,'small',{text:'本機辨識與視覺設定共用，會增加裝置負載。'});
  panel.append(hint,feedback,roadStatus);
  let saving=false;
  function syncDetection(){
    const enabled=target.CarrotWebSettingsState?.[detectionKey]===true;
    detection.hidden=hint.hidden=!prefs.yolo;
    detection.disabled=saving||typeof target.setWebSettingByKey!=='function';
    detection.setAttribute('aria-pressed',String(enabled));
    setText(detection,saving?'儲存中…':'本機物件辨識　'+(enabled?'開':'關'));
    if(!panel.hidden){
      const overlay=target.CarrotOverlayState;
      const runtime=target.CarrotDeviceRuntimeState;
      const lanes=target.CarrotLiveRuntimeState?.runtime?.params?.ShowLaneInfo;
      const road=target.CarrotVisionState?.controlState!=='live'?'等待即時影像':
        runtime?.isOffroad===true&&runtime?.isOnroad!==true?'停車模式不顯示行車路徑':
        lanes!=null&&Number(lanes)<0?'車機已關閉路徑及車道線':
        !target.CarrotVisionStageTransform?.projectionReady&&
          (!overlay?.roadCameraState?.sensor||overlay.roadCameraState.sensor==='unknown')?'等待前鏡頭資料':
        !target.CarrotVisionStageTransform?.projectionReady?'等待鏡頭校正':
        !overlay?.modelV2?.position?.x?.length?'等待道路模型':
        lanes!=null&&Number(lanes)===0?'道路投影就緒 · 車機已關閉車道線':'道路投影就緒';
      setText(roadStatus,road);
    }
  }
  function group(key, title, className, values) {
    const row = el(doc, 'div', {class:className, attrs:{role:'group','aria-label':title}});
    panel.append(el(doc, 'strong', {text:title}), row);
    return Object.entries(values).map(([id, label]) => {
      const item = button(null, () => change(key, id), row);
      setText(item, label);
      return [key, id, item];
    });
  }
  const buttons = [
    ...group('cameraTone', '攝影機亮度', 'clive-camera-tones', cameraTones),
    ...group('instruments', '儀表樣式', 'clive-instruments', instruments),
    ...group('path', '行駛路徑', 'clive-paths', paths),
  ];
  const stream = createLiveYolo(doc, target, value => setText(status, value));
  let prefs;
  function show(open) {
    panel.hidden = !open;
    if(open)syncDetection();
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
    for (const [key, id, item] of buttons) item.setAttribute('aria-pressed', String(id === prefs[key]));
    doc.body.dataset.liveCameraTone = prefs.cameraTone;
    applyInstruments(prefs.instruments);
    syncDetection();
    if (!prefs.yolo) setText(status, '周遭物件框已關閉');
    stream.update(prefs.yolo);
  }
  function update(active) {
    toggle.hidden = !active;
    if (!active) {
      show(false);
      stream.stop();
      if (prefs && target.CarrotCockpitLiveOptions === prefs) {
        delete target.CarrotCockpitLiveOptions;
        delete doc.body.dataset.liveCameraTone;
        applyInstruments('');
      }
      return;
    }
    if (!prefs) prefs = readOptions(target);
    if (target.CarrotCockpitLiveOptions !== prefs) {
      target.CarrotCockpitLiveOptions = prefs;
      paint();
    } else {if(!panel.hidden)syncDetection();stream.update(prefs.yolo);}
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
.clive-options small:empty,.clive-options small[hidden],.clive-options button[hidden]{display:none}
.clive-options button:disabled{opacity:.65}
.clive-options button[aria-pressed=true]{color:#8affea;background:#153f3c;border-color:#58deca}
.clive-options>button:first-child{float:right;width:64px}
.clive-options>button:not(:first-child){width:100%;margin-top:6px}
.clive-paths,.clive-instruments,.clive-camera-tones{display:grid;grid-auto-flow:column;grid-auto-columns:1fr;gap:6px}
/* Touch only the displayed camera pixels, including the last presented frame. */
body[data-cockpit-live=true][data-live-camera-tone=bright] #carrotStage :is(#carrotRoadVideo,#carrotLastFrameCanvas){filter:url("#live-camera-bright")}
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
