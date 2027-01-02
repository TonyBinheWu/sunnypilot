"use strict";

// Driving style, passing, turning and lane changes for the route by itself, and how long the indicator button holds. The same as in the cockpit, the device keeps them.
const DRIVING_STYLE_TEXT = {
  "zh-tw": {
    bus: "公車出站先讓它", busOn: "右前方停著的公車打左方向燈時，溫和減速，最多等約 8 秒。踩油門就照常走。白天的錄影確認過，夜間還沒有。", busOff: "照原本開過去。",
    taiwan: "台灣路況（測試中）", junction: "路口淨空", tunnel: "長隧道規則", bikes: "機車優先起步", queue: "出口排隊排在隊尾", signals: "紅黃綠燈", signalsOn: "紅燈停在停止線前；黃燈時來得及溫和停下就準備停，來不及就不加速通過；綠燈再走。看不清燈色或紅燈同時有綠色箭頭時不介入。", signalsOff: "照原本由模型判斷。", junctionOn: "有紅綠燈的路口，前方塞住、過不完時停在停止線前。平交道也一樣，不停在鐵軌上。踩油門就照常走。", junctionOff: "照原本跟著前車走，可能停在路口中間。", tunnelOn: "一公里以上的隧道裡，跟車拉到約 2.2 秒，不自己超車。", tunnelOff: "隧道裡和平常一樣。", bikesOn: "停等時機車在車頭前方，讓它先走；旁邊有機車時保持在車道中間、起步不超過 15 公里，市區跟機車多留 0.3 秒。", bikesOff: "和平常一樣起步和跟車。", queueOn: "出口前 1.5 公里內，右邊車道排隊時提早從隊尾排進去，需要時降到 80 公里。", queueOff: "照原本的距離靠過去。",
    title: "駕駛風格與換車道", style: "駕駛風格", auto: "高速公路自己超車（測試中）", turns: "路口照導航打燈轉彎", route: "照導航提前換好車道（測試中）", hold: "方向燈按鈕亮多久",
    styles: {3: "慢活", 2: "適度", 1: "標準", 0: "趕時間", null: "原本設定"}, autos: {false: "關閉", true: "開啟"}, holds: {false: "閃 7 下", true: "換完車道才熄"},
    say: {3: "車距約 2.0 秒，加速和緩，不超車。", 2: "車距約 1.7 秒，加速和緩，前車明顯慢才換道。", 1: "車距約 1.45 秒。", 0: "車距約 1.25 秒，加速較快，早一點換道。", null: "照原本的跟車設定。方向盤的車距鍵也能切換風格。"},
    planner: "目前的巡航不支援，請把「巡航速度規劃」改成 1、2 或 3，下次發動生效。",
    autoOn: "依所在車道從有空位的一側超，左邊優先，內側車道超完就離開。踩煞車、轉方向盤或撥燈桿都會停止。", autoOff: "只建議，由你打方向燈。",
    turnsOn: "路口前約 100 公尺先打燈再轉，從加速車道匯入主線也會打燈。撥燈桿就由你決定。", turnsOff: "路口不會自己打燈，也不會照導航轉彎。",
    routeOn: "往出口、岔路或轉彎那一側換，也會從加速車道匯入主線，每次先打燈約 3 秒。", routeOff: "由你換車道。",
    holdOn: "等到可以換才換，換完自動熄滅，最久 90 秒。再按一次關閉。", holdOff: "閃 7 下後熄滅，換到一半會亮到換完。",
    why: {planner: "目前的巡航不支援，請把「巡航速度規劃」改成 1、2 或 3，下次發動生效。", route: "要先打開「照導航提前換好車道」。", car: "目前只支援有後方角雷達的 EV6。", lamp: "方向燈輸出還沒就緒，請先打開「Panda/SPAS 方向燈輸出」。", unknown: "還沒認出車子，發動後再試。"}, failed: "車機沒有確認，請重試。",
    ask: "打開後，在高速公路上前車慢而旁邊車道有空位時，車子會自己打方向燈，約 3 秒後換過去超車。內側車道超完就離開。", askRoute: "打開後，車子會照導航自己打方向燈，提前換到出口、岔路或轉彎那一側的車道。",
    safe: "標線要是白色虛線才會做。駕駛監控關閉時也會自己換，請自己看好四周。雷達可能漏看車輛，請隨時準備接手。踩煞車、轉方向盤或撥方向燈桿都會停止。\n\n會同時打開「台灣標線規則」和「等後方來車」。要打開嗎？",
  },
  zh: {
    bus: "公交出站先让它", busOn: "右前方停着的公交打左转向灯时，温和减速，最多等约 8 秒。踩油门就照常走。白天的录像确认过，夜间还没有。", busOff: "照原本开过去。",
    taiwan: "台湾路况（测试中）", junction: "路口净空", tunnel: "长隧道规则", bikes: "摩托车优先起步", queue: "出口排队排在队尾", signals: "红黄绿灯", signalsOn: "红灯停在停止线前；黄灯时来得及温和停下就准备停，来不及就不加速通过；绿灯再走。看不清灯色或红灯同时有绿色箭头时不介入。", signalsOff: "照原本由模型判断。", junctionOn: "有红绿灯的路口，前方堵住、过不完时停在停止线前。铁路道口也一样，不停在铁轨上。踩油门就照常走。", junctionOff: "照原本跟着前车走，可能停在路口中间。", tunnelOn: "一公里以上的隧道里，跟车拉到约 2.2 秒，不自己超车。", tunnelOff: "隧道里和平常一样。", bikesOn: "停等时摩托车在车头前方，让它先走；旁边有摩托车时保持在车道中间、起步不超过 15 公里，市区跟摩托车多留 0.3 秒。", bikesOff: "和平常一样起步和跟车。", queueOn: "出口前 1.5 公里内，右边车道排队时提早从队尾排进去，需要时降到 80 公里。", queueOff: "照原本的距离靠过去。",
    title: "驾驶风格与变道", style: "驾驶风格", auto: "高速公路自己超车（测试中）", turns: "路口照导航打灯转弯", route: "照导航提前变好车道（测试中）", hold: "转向灯按钮亮多久",
    styles: {3: "慢活", 2: "适度", 1: "标准", 0: "赶时间", null: "原本设置"}, autos: {false: "关闭", true: "开启"}, holds: {false: "闪 7 下", true: "换完车道才灭"},
    say: {3: "车距约 2.0 秒，加速和缓，不超车。", 2: "车距约 1.7 秒，加速和缓，前车明显慢才变道。", 1: "车距约 1.45 秒。", 0: "车距约 1.25 秒，加速较快，早一点变道。", null: "照原本的跟车设置。方向盘的车距键也能切换风格。"},
    planner: "目前的巡航不支持，请把“巡航速度规划”改成 1、2 或 3，下次启动生效。",
    autoOn: "依所在车道从有空位的一侧超，左边优先，内侧车道超完就离开。踩刹车、转方向盘或拨灯杆都会停止。", autoOff: "只建议，由你打转向灯。",
    turnsOn: "路口前约 100 米先打灯再转，从加速车道汇入主线也会打灯。拨灯杆就由你决定。", turnsOff: "路口不会自己打灯，也不会照导航转弯。",
    routeOn: "往出口、岔路或转弯那一侧变，也会从加速车道汇入主线，每次先打灯约 3 秒。", routeOff: "由你变道。",
    holdOn: "等到可以换才换，换完自动熄灭，最久 90 秒。再按一次关闭。", holdOff: "闪 7 下后熄灭，换到一半会亮到换完。",
    why: {planner: "目前的巡航不支持，请把“巡航速度规划”改成 1、2 或 3，下次启动生效。", route: "要先打开“照导航提前变好车道”。", car: "目前只支持有后方角雷达的 EV6。", lamp: "转向灯输出还没就绪，请先打开“Panda/SPAS 转向灯输出”。", unknown: "还没认出车子，启动后再试。"}, failed: "车机没有确认，请重试。",
    ask: "打开后，在高速公路上前车慢而旁边车道有空位时，车子会自己打转向灯，约 3 秒后变过去超车。内侧车道超完就离开。", askRoute: "打开后，车子会照导航自己打转向灯，提前变到出口、岔路或转弯那一侧的车道。",
    safe: "标线要是白色虚线，而且摄像头看到你注视前方时才会做。雷达可能漏看车辆，请随时准备接手。踩刹车、转方向盘或拨转向灯杆都会停止。\n\n会同时打开“台湾标线规则”和“等后方来车”。要打开吗？",
  },
  ko: {
    bus: "정류장을 떠나는 버스 먼저", busOn: "오른쪽 앞에 서 있는 버스가 왼쪽 방향지시등을 켜면 부드럽게 감속하고 최대 약 8초 기다립니다. 가속 페달을 밟으면 그대로 갑니다. 낮 영상으로만 확인했습니다.", busOff: "평소처럼 지나갑니다.",
    taiwan: "대만 도로 상황 (시험)", junction: "교차로 비우기", tunnel: "긴 터널 규칙", bikes: "오토바이 먼저 출발", queue: "출구 줄 끝에 서기", signals: "신호등", signalsOn: "빨간불이면 정지선 앞에 멈추고, 노란불이면 부드럽게 멈출 수 있을 때 멈출 준비를 하며, 초록불에 출발합니다. 색이 불분명하거나 빨간불과 초록 화살표가 함께 켜지면 개입하지 않습니다.", signalsOff: "평소처럼 모델이 판단합니다.", junctionOn: "신호등이 있는 교차로에서 앞이 막혀 다 지나갈 수 없으면 정지선 앞에 멈춥니다. 철도 건널목에서도 선로 위에 멈추지 않습니다. 가속 페달을 밟으면 그대로 갑니다.", junctionOff: "앞차를 따라가며 교차로 안에 멈출 수 있습니다.", tunnelOn: "1km가 넘는 터널에서는 차간을 약 2.2초로 늘리고 스스로 추월하지 않습니다.", tunnelOff: "터널에서도 평소와 같습니다.", bikesOn: "정지 중 앞에 오토바이가 있으면 먼저 보내고, 옆에 있으면 15km/h 이하로 출발하며, 시내에서는 0.3초 더 떨어집니다.", bikesOff: "평소처럼 출발하고 따라갑니다.", queueOn: "출구 1.5km 안에서 오른쪽 차로가 밀리면 줄 끝으로 일찍 들어가며 필요하면 80km/h까지 줄입니다.", queueOff: "평소 거리에서 이동합니다.",
    title: "주행 스타일과 차로 변경", style: "주행 스타일", auto: "고속도로에서 스스로 추월 (시험)", turns: "교차로에서 경로대로 깜빡이와 회전", route: "경로에 맞춰 미리 차로 변경 (시험)", hold: "방향지시등 버튼 유지 시간",
    styles: {3: "느긋하게", 2: "여유롭게", 1: "표준", 0: "서두르기", null: "기존 설정"}, autos: {false: "끔", true: "켬"}, holds: {false: "7회 점멸", true: "변경이 끝날 때까지"},
    say: {3: "차간 약 2.0초, 부드러운 가속, 추월 안 함.", 2: "차간 약 1.7초, 부드러운 가속, 앞차가 확실히 느릴 때만 변경.", 1: "차간 약 1.45초.", 0: "차간 약 1.25초, 빠른 가속, 더 일찍 변경.", null: "기존 차간 설정을 따릅니다. 핸들의 차간 버튼으로도 바꿀 수 있습니다."},
    planner: "현재 크루즈에서는 지원되지 않습니다. 크루즈 속도 계획을 1, 2, 3으로 바꾸세요. 다음 시동부터 적용됩니다.",
    autoOn: "비어 있는 쪽으로 추월하며 왼쪽이 우선이고, 안쪽 차로는 다시 비웁니다. 브레이크, 핸들, 레버로 멈춥니다.", autoOff: "제안만 하며 깜빡이는 직접 켭니다.",
    turnsOn: "교차로 약 100m 전에 깜빡인 뒤 회전합니다. 가속 차로에서 본선으로 들어갈 때도 깜빡입니다. 레버를 쓰면 운전자가 정합니다.", turnsOff: "교차로에서 스스로 깜빡이를 켜거나 회전하지 않습니다.",
    routeOn: "출구, 갈림길, 회전 쪽으로, 그리고 가속 차로에서 본선으로 변경하며 매번 약 3초 먼저 깜빡입니다.", routeOff: "운전자가 차로를 변경합니다.",
    holdOn: "가능해질 때까지 기다렸다가 끝나면 꺼집니다. 최대 90초. 다시 누르면 꺼집니다.", holdOff: "7회 점멸 후 꺼지며, 변경 중에는 끝날 때까지 유지됩니다.",
    why: {planner: "현재 크루즈에서는 지원되지 않습니다. 크루즈 속도 계획을 1, 2, 3으로 바꾸세요. 다음 시동부터 적용됩니다.", route: "먼저 경로에 맞춘 차로 변경을 켜세요.", car: "현재 후측방 레이더가 있는 EV6만 지원합니다.", lamp: "방향지시등 출력이 준비되지 않았습니다. 먼저 Panda/SPAS 방향지시등 출력을 켜세요.", unknown: "차량을 아직 인식하지 못했습니다. 시동 후 다시 시도하세요."}, failed: "기기가 확인하지 않았습니다. 다시 시도하세요.",
    ask: "켜면 고속도로에서 앞차가 느리고 옆 차로가 비었을 때 차가 스스로 깜빡이를 켜고 약 3초 뒤 추월합니다. 추월 후 안쪽 차로는 다시 비웁니다.", askRoute: "켜면 경로에 따라 차가 스스로 깜빡이를 켜고 출구, 갈림길, 회전 쪽 차로로 미리 변경합니다.",
    safe: "흰색 점선에서만 작동합니다. 운전자 모니터링이 꺼져 있어도 작동하니 주변을 직접 살피세요. 레이더가 차량을 놓칠 수 있으니 항상 개입할 준비를 하세요. 브레이크, 핸들, 레버로 멈춥니다.\n\n'대만 차선 규칙'과 '뒤에서 오는 차량 대기'도 함께 켜집니다. 켤까요?",
  },
  en: {
    bus: "Let buses leave their stop", busOn: "Slows gently when a bus that stands ahead on the right signals to the left, and waits about 8 s at most. The gas pedal goes on. Checked with recordings by day, not yet at night.", busOff: "Drives on as before.",
    taiwan: "Roads in Taiwan (trial)", junction: "Keep junctions clear", tunnel: "Rules for long tunnels", bikes: "Motorcycles go first", queue: "Join the exit queue at its end", signals: "Traffic lights", signalsOn: "Stops before the line at red. At yellow it gets ready to stop where that is possible gently, else it goes on without speeding up. Starts at green. It stays out of it when the colour is unclear or a green arrow is lit beside red.", signalsOff: "The model decides as before.", junctionOn: "At junctions with traffic lights it stops before the line when there is no room beyond, and never on a level crossing. The gas pedal goes on.", junctionOff: "Follows the vehicle ahead and may stop on the junction.", tunnelOn: "In tunnels of more than a kilometre it keeps about 2.2 s and passes nobody by itself.", tunnelOff: "In tunnels as everywhere.", bikesOn: "A motorcycle in front of us at the light goes first, beside one we keep to the middle of the lane and start at 15 km/h at most, and in town it keeps 0.3 s more behind one.", bikesOff: "Starts and follows as usual.", queueOn: "Within 1.5 km of the exit it joins a queue on the right at its end, and comes down to 80 km/h for it.", queueOff: "Moves over at the usual distance.",
    title: "Driving style and lane changes", style: "Driving style", auto: "Passes on motorways by itself (trial)", turns: "Signals and turns at junctions of the route", route: "Changes lanes in time for the route (trial)", hold: "How long the indicator button holds",
    styles: {3: "Sloth", 2: "Chill", 1: "Standard", 0: "Hurry", null: "As before"}, autos: {false: "Off", true: "On"}, holds: {false: "7 flashes", true: "Until the change is done"},
    say: {3: "About 2.0 s behind, gentle acceleration, no passing.", 2: "About 1.7 s behind, gentle acceleration, changes lanes only behind a clearly slower vehicle.", 1: "About 1.45 s behind.", 0: "About 1.25 s behind, brisker acceleration, changes lanes earlier.", null: "Follows the settings as before. The gap button on the wheel changes the style too."},
    planner: "Not with the present cruise. Set the cruise speed planner to 1, 2 or 3, it takes effect at the next start.",
    autoOn: "Passes on the side that is free, the left first, and leaves the inner lane again. The brake, the wheel or the lever stops it.", autoOff: "Only suggests, you signal.",
    turnsOn: "Signals about 100 m before the junction, then turns. Signals from the acceleration lane too. With the lever you decide.", turnsOff: "Neither signals nor turns at junctions by itself.",
    routeOn: "To the side of the exit, fork or turn, and from the acceleration lane onto the main road, signals about 3 s first each time.", routeOff: "You change lanes.",
    holdOn: "Waits until the change is possible and turns off afterwards, 90 s at most. Press again to turn it off.", holdOff: "Off after 7 flashes, a change that has begun keeps it on.",
    why: {planner: "Not with the present cruise. Set the cruise speed planner to 1, 2 or 3, it takes effect at the next start.", route: "Switch on the lane changes for the route first.", car: "Only for the EV6 with rear corner radars so far.", lamp: "The indicator output is not ready, switch on Panda/SPAS turn signal output first.", unknown: "The car is not recognized yet, try after starting it."}, failed: "The device did not confirm, try again.",
    ask: "With this on the car signals by itself on a motorway when the vehicle ahead is slow and a lane beside is free, and passes about 3 seconds later. It leaves the inner lane again afterwards.", askRoute: "With this on the car signals by itself and changes in time to the side of the exit, the fork or the turn of the route.",
    safe: "Only over a white dashed line. It also works with driver monitoring switched off, so watch the road yourself. The radars can miss vehicles, so be ready to take over. The brake, the wheel or the lever stops it.\n\nIt also switches on the lane line rules for Taiwan and waiting for vehicles from behind. Switch it on?",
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
  const rows = [["style", text.styles, [3, 2, 1, 0, null]], ["auto", text.autos, [false, true]], ["turns", text.autos, [false, true]], ["route", text.autos, [false, true]], ["hold", text.holds, [false, true]],
    ...["signals", "junction", "tunnel", "bikes", "bus", "queue"].map((name) => [name, text.autos, [false, true]])].map(([name, words, keys]) => {
    if (name === "signals") card.append(make("strong", "", text.taiwan));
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
  // Why a switch cannot be used now
  const REASON = {auto: "autoReason", route: "autoReason", turns: "turnsReason", queue: "queueReason"};
  const reasonOf = (name) => ["signals", "junction", "tunnel", "bikes", "bus"].includes(name) ? value.styles ? null : "planner" : value[REASON[name]];
  function draw() {
    for (const row of rows) {
      const blocked = !value || row.name === "style" && !value.styles || Boolean(reasonOf(row.name));
      for (const {key, button} of row.buttons) {
        const on = value !== null && value[row.name] === key;
        button.disabled = busy || blocked;
        button.setAttribute("aria-pressed", String(on));
        button.style.cssText = `min-height:48px;padding:0 18px;border-radius:12px;font-weight:700;${on ? "background:#17a673;color:#fff" : ""}`;
      }
      row.say.textContent = note || (!value ? "" : row.name === "style" ? value.styles ? text.say[value.style] : text.planner
        : reasonOf(row.name) ? text.why[reasonOf(row.name)] || text.why.unknown
          : text[row.name + (value[row.name] ? "On" : "Off")]);
    }
  }
  async function call(body) {
    const response = await fetch(URL_STYLE, body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {cache: "no-store"});
    const answer = await response.json();
    if (!response.ok || answer.ok !== true) throw new Error(answer.error || "refused");
    return answer;
  }
  async function choose(body) {
    const ask = body.auto === true ? text.ask : body.route === true ? text.askRoute : "";
    if (busy || ask && !confirm(ask + "\n\n" + text.safe)) return;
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
