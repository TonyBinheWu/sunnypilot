"use strict";

// Driving style, lane changes by itself and how long the indicator button holds. The same as in the cockpit, the device keeps them.
const DRIVING_STYLE_TEXT = {
  "zh-tw": {
    title: "駕駛風格與換車道", style: "駕駛風格", auto: "自己換車道（測試中）", hold: "方向燈按鈕亮多久",
    styles: {3: "慢活", 2: "適度", 1: "標準", 0: "趕時間", null: "原本設定"}, autos: {false: "關閉", true: "開啟"}, holds: {false: "閃 7 下", true: "換完車道才熄"},
    say: {3: "車距約 2.0 秒，加速和緩，不建議換道。", 2: "車距約 1.7 秒，加速和緩，前車明顯慢才建議換道。", 1: "車距約 1.45 秒。", 0: "車距約 1.25 秒，加速較快，早一點建議換道。", null: "照原本的跟車設定。方向盤的車距鍵也能切換風格。"},
    planner: "目前的巡航不支援，請把「巡航速度規劃」改成 1、2 或 3，下次發動生效。",
    autoOn: "會先打燈約 3 秒再換。踩煞車、轉方向盤或撥燈桿都會停止。", autoOff: "只建議，由你打方向燈。",
    holdOn: "等到可以換才換，換完自動熄滅，最久 90 秒。再按一次關閉。", holdOff: "閃 7 下後熄滅，換到一半會亮到換完。",
    why: {car: "目前只支援有後方角雷達的 EV6。", lamp: "方向燈輸出還沒就緒，請先打開「Panda/SPAS 方向燈輸出」。", unknown: "還沒認出車子，發動後再試。"}, failed: "車機沒有確認，請重試。",
    ask: "打開後，前車慢而旁邊有空位時，車子會自己打方向燈，約 3 秒後自己換車道。\n\n只在時速 60 公里以上、標線是白色虛線，而且鏡頭看到你注視前方時才會做。雷達可能漏看車輛，請隨時準備接手。踩煞車、轉方向盤或撥方向燈桿都會停止。\n\n會同時打開「台灣標線規則」和「等後方來車」。要打開嗎？",
  },
  zh: {
    title: "驾驶风格与变道", style: "驾驶风格", auto: "自己变道（测试中）", hold: "转向灯按钮亮多久",
    styles: {3: "慢活", 2: "适度", 1: "标准", 0: "赶时间", null: "原本设置"}, autos: {false: "关闭", true: "开启"}, holds: {false: "闪 7 下", true: "换完车道才灭"},
    say: {3: "车距约 2.0 秒，加速和缓，不建议变道。", 2: "车距约 1.7 秒，加速和缓，前车明显慢才建议变道。", 1: "车距约 1.45 秒。", 0: "车距约 1.25 秒，加速较快，早一点建议变道。", null: "照原本的跟车设置。方向盘的车距键也能切换风格。"},
    planner: "目前的巡航不支持，请把“巡航速度规划”改成 1、2 或 3，下次启动生效。",
    autoOn: "会先打灯约 3 秒再换。踩刹车、转方向盘或拨灯杆都会停止。", autoOff: "只建议，由你打转向灯。",
    holdOn: "等到可以换才换，换完自动熄灭，最久 90 秒。再按一次关闭。", holdOff: "闪 7 下后熄灭，换到一半会亮到换完。",
    why: {car: "目前只支持有后方角雷达的 EV6。", lamp: "转向灯输出还没就绪，请先打开“Panda/SPAS 转向灯输出”。", unknown: "还没认出车子，启动后再试。"}, failed: "车机没有确认，请重试。",
    ask: "打开后，前车慢而旁边有空位时，车子会自己打转向灯，约 3 秒后自己变道。\n\n只在时速 60 公里以上、标线是白色虚线，而且摄像头看到你注视前方时才会做。雷达可能漏看车辆，请随时准备接手。踩刹车、转方向盘或拨转向灯杆都会停止。\n\n会同时打开“台湾标线规则”和“等后方来车”。要打开吗？",
  },
  ko: {
    title: "주행 스타일과 차로 변경", style: "주행 스타일", auto: "스스로 차로 변경 (시험)", hold: "방향지시등 버튼 유지 시간",
    styles: {3: "느긋하게", 2: "여유롭게", 1: "표준", 0: "서두르기", null: "기존 설정"}, autos: {false: "끔", true: "켬"}, holds: {false: "7회 점멸", true: "변경이 끝날 때까지"},
    say: {3: "차간 약 2.0초, 부드러운 가속, 차로 변경 제안 없음.", 2: "차간 약 1.7초, 부드러운 가속, 앞차가 확실히 느릴 때만 제안.", 1: "차간 약 1.45초.", 0: "차간 약 1.25초, 빠른 가속, 차로 변경을 일찍 제안.", null: "기존 차간 설정을 따릅니다. 핸들의 차간 버튼으로도 바꿀 수 있습니다."},
    planner: "현재 크루즈에서는 지원되지 않습니다. 크루즈 속도 계획을 1, 2, 3으로 바꾸세요. 다음 시동부터 적용됩니다.",
    autoOn: "약 3초 먼저 깜빡인 뒤 변경합니다. 브레이크, 핸들, 레버로 멈춥니다.", autoOff: "제안만 하며 깜빡이는 직접 켭니다.",
    holdOn: "가능해질 때까지 기다렸다가 끝나면 꺼집니다. 최대 90초. 다시 누르면 꺼집니다.", holdOff: "7회 점멸 후 꺼지며, 변경 중에는 끝날 때까지 유지됩니다.",
    why: {car: "현재 후측방 레이더가 있는 EV6만 지원합니다.", lamp: "방향지시등 출력이 준비되지 않았습니다. 먼저 Panda/SPAS 방향지시등 출력을 켜세요.", unknown: "차량을 아직 인식하지 못했습니다. 시동 후 다시 시도하세요."}, failed: "기기가 확인하지 않았습니다. 다시 시도하세요.",
    ask: "켜면 앞차가 느리고 옆 차로가 비었을 때 차가 스스로 깜빡이를 켜고 약 3초 뒤 차로를 변경합니다.\n\n시속 60km 이상, 흰색 점선, 운전자가 앞을 보고 있을 때만 작동합니다. 레이더가 차량을 놓칠 수 있으니 항상 개입할 준비를 하세요. 브레이크, 핸들, 레버로 멈춥니다.\n\n'대만 차선 규칙'과 '뒤에서 오는 차량 대기'도 함께 켜집니다. 켤까요?",
  },
  en: {
    title: "Driving style and lane changes", style: "Driving style", auto: "Changes lanes by itself (trial)", hold: "How long the indicator button holds",
    styles: {3: "Sloth", 2: "Chill", 1: "Standard", 0: "Hurry", null: "As before"}, autos: {false: "Off", true: "On"}, holds: {false: "7 flashes", true: "Until the change is done"},
    say: {3: "About 2.0 s behind, gentle acceleration, no lane suggestions.", 2: "About 1.7 s behind, gentle acceleration, suggests a lane only behind a clearly slower vehicle.", 1: "About 1.45 s behind.", 0: "About 1.25 s behind, brisker acceleration, earlier lane suggestions.", null: "Follows the settings as before. The gap button on the wheel changes the style too."},
    planner: "Not with the present cruise. Set the cruise speed planner to 1, 2 or 3, it takes effect at the next start.",
    autoOn: "Signals about 3 s first. The brake, the wheel or the lever stops it.", autoOff: "Only suggests, you signal.",
    holdOn: "Waits until the change is possible and turns off afterwards, 90 s at most. Press again to turn it off.", holdOff: "Off after 7 flashes, a change that has begun keeps it on.",
    why: {car: "Only for the EV6 with rear corner radars so far.", lamp: "The indicator output is not ready, switch on Panda/SPAS turn signal output first.", unknown: "The car is not recognized yet, try after starting it."}, failed: "The device did not confirm, try again.",
    ask: "With this on the car signals by itself when the vehicle ahead is slow and the lane beside is free, and changes lanes about 3 seconds later.\n\nOnly from 60 km/h, over a white dashed line, and while the camera sees you looking ahead. The radars can miss vehicles, so be ready to take over. The brake, the wheel or the lever stops it.\n\nIt also switches on the lane line rules for Taiwan and waiting for vehicles from behind. Switch it on?",
  },
};

function drivingStyleCard() {
  const text = DRIVING_STYLE_TEXT[LANG] || DRIVING_STYLE_TEXT.en, URL_STYLE = "/api/driving-style";
  const make = (tag, className = "", content = "") => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.textContent = content;
    if (tag === "button") node.type = "button";
    return node;
  };
  const card = make("section", "setting");
  card.id = "drivingStyle";
  card.append(make("strong", "", text.title));
  let value = null, busy = false, note = "";
  const rows = [["style", text.styles, [3, 2, 1, 0, null]], ["auto", text.autos, [false, true]], ["hold", text.holds, [false, true]]].map(([name, words, keys]) => {
    const box = make("div"), say = make("p", "muted");
    box.style.cssText = "display:flex;flex-wrap:wrap;gap:8px;margin:8px 0";
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", text[name]);
    say.setAttribute("role", "status");
    const buttons = keys.map((key) => {
      const button = make("button", "smallBtn", words[key]);
      button.onclick = () => void choose({[name]: key});
      box.append(button);
      return {key, button};
    });
    card.append(make("p", "", text[name]), box, say);
    return {name, say, buttons};
  });
  function draw() {
    for (const row of rows) {
      const blocked = !value || row.name === "style" && !value.styles || row.name === "auto" && Boolean(value.autoReason);
      for (const {key, button} of row.buttons) {
        const on = value !== null && value[row.name] === key;
        button.disabled = busy || blocked;
        button.setAttribute("aria-pressed", String(on));
        button.style.cssText = `min-height:48px;padding:0 18px;border-radius:12px;font-weight:700;${on ? "background:#17a673;color:#fff" : ""}`;
      }
      row.say.textContent = note || (!value ? "" : row.name === "style" ? value.styles ? text.say[value.style] : text.planner
        : row.name === "auto" ? value.autoReason ? text.why[value.autoReason] || text.why.unknown : value.auto ? text.autoOn : text.autoOff
          : value.hold ? text.holdOn : text.holdOff);
    }
  }
  async function call(body) {
    const response = await fetch(URL_STYLE, body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {cache: "no-store"});
    const answer = await response.json();
    if (!response.ok || answer.ok !== true) throw new Error(answer.error || "refused");
    return answer;
  }
  async function choose(body) {
    if (busy || body.auto === true && !confirm(text.ask)) return;
    busy = true; note = ""; draw();
    try { value = await call(body); } catch { note = text.failed; }
    busy = false; draw();
  }
  async function look() {
    if (busy || document.hidden) return;
    let found = null;
    try { found = await call(); } catch { /* The next look may work. */ }
    if (!busy && found) { value = found; draw(); }
  }
  draw();
  void look();
  // The gap button on the steering wheel changes the style as well
  let gone = 0;
  const clock = setInterval(() => { if (card.isConnected) { gone = 0; void look(); } else if (++gone > 3) clearInterval(clock); }, 2000);
  return card;
}
