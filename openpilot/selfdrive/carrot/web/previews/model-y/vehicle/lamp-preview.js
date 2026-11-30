import {readLampState,observeLampSupport} from "./lamp-state.js";

const UNKNOWN = readLampState(null,0,0);
const keys = ["left","right","brake","lowBeam","highBeam"];
const gearLabels = {park:"P",reverse:"R",neutral:"N",drive:"D",sport:"S",low:"L",brake:"B",eco:"E",manumatic:"M"};
const connectionLabels = {
  connecting:"正在連線", waiting:"等待車況", live:"車機唯讀", invalid:"CAN 資料無效",
  stale:"車況已過期", disconnected:"已斷線",
};

export function lampPanel() {
  return '<div id="lamp-mount"></div><div class="preset-row"><button data-action="show-front">斜前方</button><button data-action="show-rear">斜後方</button></div>'+
    '<div class="lamp-status" aria-label="目前燈號">'+
    keys.map((key,i)=>'<output data-lamp="'+key+'" aria-live="off"><span>'+["左方向燈","右方向燈","煞車燈","近光燈","遠光燈"][i]+'</span><span class="lamp-value"></span></output>').join("")+
    '<span id="lamp-empty" hidden>尚未收到可顯示的燈號</span></div>'+
    '<div class="fixture-buttons" aria-label="示範燈號">'+
    ["left","right","hazard","brake","lowBeam","highBeam"].map((k,i)=>'<button data-action="demo-'+k+'" aria-pressed="false">'+["左轉","右轉","雙閃","煞車","近光","遠光"][i]+'</button>').join("")+'</div>'+
    '<details class="lamp-source"><summary>資料來源 · <span id="lamp-source-label"></span></summary>'+
    '<p class="lamp-explain">實車只列出此線束已回報的燈號。EV6 示意車的車頭、車尾與後照鏡共用同側相位；曾有回報但資料中斷時顯示「未知」。</p>'+
    '<form class="live-source"><input class="field" id="vehicle-host" aria-label="車機 IP 或主機名稱，含網頁連接埠" placeholder="車機 IP:連接埠" autocomplete="off" spellcheck="false"><button type="submit">讀取車機</button></form>'+
    '<div class="live-row"><button data-action="demo-source">切回示範</button></div><p class="lamp-explain" id="lamp-connection" role="status"></p></details>';
}

export function createLampPreview(view, onVehicle) {
  const demo={turn:"dark",brake:false,lowBeam:false,highBeam:false};
  let live=false, status="", receiver=null, epoch=0, sample=null, sampleMs=null, error="";
  let suspended = document.hidden;
  const seen = new Set();
  let phaseStart=0, timer=0, driving=false, lastHost="", current=UNKNOWN, previousVehicle="";

  function refreshPanel() {
    if (!document.querySelector("#lamp-mount")) return;
    for (const output of document.querySelectorAll("[data-lamp]")) {
      output.hidden = live && !seen.has(output.dataset.lamp);
      const val=current[output.dataset.lamp], state=val === null ? "unknown" : val ? "on" : "off";
      if (output.dataset.state === state) continue;
      output.dataset.state=state;
      output.querySelector(".lamp-value").textContent = val === null ? "未知" : val ? "亮" : "熄";
    }
    document.querySelector("#lamp-empty").hidden = !live || seen.size > 0;
    document.querySelector(".fixture-buttons").hidden = live;
    for (const b of document.querySelectorAll(".fixture-buttons button")) {
      const key=b.dataset.action.slice(5);
      const active=key==="hazard" ? demo.turn==="both" : key==="left" || key==="right" ? demo.turn===key : demo[key];
      b.setAttribute("aria-pressed",String(active));
    }
    const mode=document.querySelector("#parked-car").dataset.mode;
    for (const b of document.querySelectorAll(".preset-row button")) b.disabled=mode !== "park";
    document.querySelector("#lamp-source-label").textContent=live ? (connectionLabels[status] || "車機唯讀") : "離線示範";
    document.querySelector("#lamp-connection").textContent=error || (live ? "正在讀取車機回報的 carState。" : "可使用與車機網頁相同的位址進行唯讀連線。");
    document.querySelector('[data-action="demo-source"]').hidden=!live;
  }
  function update() {
    clearTimeout(timer);
    if (suspended) return;
    const now=performance.now();
    let data,stamp,gear,speed;
    if (live) {
      data=sample; stamp=sampleMs;
      const fresh=data?.canValid===true && data.canTimeout===false && Number.isFinite(stamp) && now>=stamp && now-stamp<500;
      gear=fresh ? gearLabels[data.gearShifter] || null : null;
      speed=fresh && Number.isFinite(data.vEgo) ? Math.round(Math.abs(data.vEgo)*3.6) : null;
      // The receiver owns the deadline for live samples and clears stale state.
    } else {
      const elapsed=Math.max(0,now-phaseStart);
      const lit=Math.floor(elapsed/420)%2===0;
      data={canValid:true,canTimeout:false,brakeLampState:demo.brake ? "on" : "off",lightingStateValid:true,
        lowBeamOn:demo.lowBeam,highBeamOn:demo.highBeam,turnLampPhaseValid:true,turnLampState:lit ? demo.turn : "dark"};
      stamp=now; gear=driving ? "D" : "P"; speed=driving ? 48 : 0;
      if (demo.turn!=="dark" && !document.hidden) timer=setTimeout(update,Math.max(1,Math.ceil(420-(elapsed%420))));
    }
    const mode=gear==="P" && speed===0 && (!live || Math.abs(data.vEgo)<.1) ? "park" : gear ? "drive" : "unknown";
    const next=readLampState(data,stamp,now);
    if (live) observeLampSupport(seen,next);
    const lampChanged=keys.some(key=>next[key]!==current[key]); current=next;
    view.setMode(mode); view.setLamps(current);
    const vehicleKey=[gear,speed,mode,live,status].join("|");
    if (previousVehicle!==vehicleKey) {
      previousVehicle=vehicleKey;
      onVehicle({gear,speed,mode,live,status,sourceLabel:live ? (connectionLabels[status] || "車機唯讀") : "離線預覽"});
      refreshPanel();
    } else if (lampChanged) refreshPanel();
  }
  function disconnect() {
    epoch++;
    receiver?.close(); receiver=null; sample=null; sampleMs=null; error=""; seen.clear();
  }
  async function start(address) {
    let url;
    try {
      const input=address.trim();
      if (!input) throw Error();
      const parsed=new URL(input.includes("://") ? input : "http://"+input);
      if (!["http:","https:","ws:","wss:"].includes(parsed.protocol) || !parsed.hostname || parsed.username || parsed.password) throw Error();
      const scheme=["https:","wss:"].includes(parsed.protocol) || location.protocol==="https:" ? "wss:" : "ws:";
      url=scheme+"//"+parsed.host+"/ws/raw/carState";
      lastHost=input;
    } catch { error="請輸入車機網頁的 IP 或主機名稱與連接埠。"; refreshPanel(); return; }
    disconnect(); live=true; status="connecting"; const generation=epoch;
    update(); refreshPanel();
    if (suspended) return;
    try {
      const {createLampReceiver} = await import("./lamp-receiver.js");
      if (generation !== epoch || suspended) return;
      receiver=createLampReceiver(url,{
        onSample:(data,at)=>{ if (generation!==epoch) return; sample=data; sampleMs=at; update(); },
        onStatus:next=>{
          if (generation!==epoch) return;
          if (next==="waiting") seen.clear();
          status=next; update();
        },
      });
    } catch {
      if (generation !== epoch) return;
      status="disconnected"; error="無法建立唯讀連線，請確認位址與瀏覽器連線狀態。"; update();
    }
  }
  function bindPanel() {
    const input=document.querySelector("#vehicle-host");
    if (!input) return;
    const local=["localhost","127.0.0.1","[::1]"].includes(location.hostname);
    input.value=lastHost || (location.protocol!=="file:" && !local ? location.host : "");
    input.form.addEventListener("submit",e=>{ e.preventDefault(); start(input.value); });
    refreshPanel();
  }
  function demoAction(key) {
    if (key==="source") { disconnect(); live=false; status=""; update(); return; }
    if (live) return;
    if (["left","right","hazard"].includes(key)) {
      const target=key==="hazard" ? "both" : key;
      demo.turn=demo.turn===target ? "dark" : target; phaseStart=performance.now();
    } else if (["brake","lowBeam","highBeam"].includes(key)) demo[key]=!demo[key];
    update();
    // The selection can change while the current flash phase is already dark.
    refreshPanel();
  }
  return {update,bindPanel,demoAction,
    readCurrentDevice() { start(location.host); },
    resume() {
      const wasSuspended = suspended;
      suspended = false;
      if (wasSuspended && live && lastHost) start(lastHost);
      else update();
    },
    setDriving(value) { if (driving!==value) { driving=value; update(); } },
    get isLive() { return live; },
    suspend() {
      if (live) { disconnect(); status="disconnected"; update(); }
      suspended = true;
      clearTimeout(timer);
    },
  };
}
