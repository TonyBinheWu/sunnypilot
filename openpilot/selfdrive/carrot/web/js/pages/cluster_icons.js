"use strict";

// What the codes of a vehicle beside us look like in the EV6's cluster, a test in P. See selfdrive/car/cluster_icon_test.py.
const CLUSTER_ICON_TEXT = {
  "zh-tw": {
    title: "儀表圖案測試", badge: "車子不會動",
    how: "正常發動，排 P 檔，巡航關閉。儀表左側會依序顯示代碼 1 到 7，每個 3 秒，中間空 1 秒；右側固定是汽車，當作對照。請用另一支手機錄下儀表。也可以點一個代碼，單獨看 10 秒。",
    all: "依序播放 1～7", stop: "停止", now: "現在顯示代碼 ", gap: "換下一個", failed: "車機沒有確認，請重試。",
    why: {car: "", unknown: "還沒認出車子，發動後再試。", offroad: "請先發動車子。", can: "車輛訊號不正常", not_park: "請排到 P 檔", moving: "車子要停著", openpilot: "請先關閉巡航和輔助駕駛", stopped: "已停止，儀表已恢復", done: "播放完了，儀表已恢復", no_answer: "車機沒有回應，請重試"},
  },
  zh: {
    title: "仪表图案测试", badge: "车子不会动",
    how: "正常启动，挂 P 挡，巡航关闭。仪表左侧会依次显示代码 1 到 7，每个 3 秒，中间空 1 秒；右侧固定是汽车，当作对照。请用另一部手机录下仪表。也可以点一个代码，单独看 10 秒。",
    all: "依次播放 1～7", stop: "停止", now: "现在显示代码 ", gap: "换下一个", failed: "车机没有确认，请重试。",
    why: {car: "", unknown: "还没认出车子，启动后再试。", offroad: "请先启动车子。", can: "车辆信号不正常", not_park: "请挂到 P 挡", moving: "车子要停着", openpilot: "请先关闭巡航和辅助驾驶", stopped: "已停止，仪表已恢复", done: "播放完了，仪表已恢复", no_answer: "车机没有回应，请重试"},
  },
  ko: {
    title: "계기판 아이콘 시험", badge: "차는 움직이지 않습니다",
    how: "평소처럼 시동을 걸고 P단, 크루즈 끔. 계기판 왼쪽에 코드 1~7이 3초씩, 1초 간격으로 표시되고 오른쪽은 비교용 자동차입니다. 다른 휴대폰으로 계기판을 촬영하세요. 코드 하나를 눌러 10초 동안 볼 수도 있습니다.",
    all: "1~7 차례로 표시", stop: "중지", now: "현재 코드 ", gap: "다음으로", failed: "기기가 확인하지 않았습니다. 다시 시도하세요.",
    why: {car: "", unknown: "차량을 아직 인식하지 못했습니다.", offroad: "먼저 시동을 거세요.", can: "차량 신호가 비정상입니다", not_park: "P단으로 바꾸세요", moving: "차가 멈춰 있어야 합니다", openpilot: "크루즈와 주행 보조를 끄세요", stopped: "중지됨, 계기판 복원됨", done: "끝났습니다, 계기판 복원됨", no_answer: "기기가 응답하지 않습니다"},
  },
  en: {
    title: "Cluster icon test", badge: "The car does not move",
    how: "Start the car as usual, P, cruise off. The left of the cluster shows the codes 1 to 7, 3 seconds each with 1 second between, the right always a car to compare. Film the cluster with another phone. Tap one code to see it alone for 10 seconds.",
    all: "Show 1 to 7", stop: "Stop", now: "Now showing code ", gap: "Next one", failed: "The device did not confirm, try again.",
    why: {car: "", unknown: "The car is not recognized yet.", offroad: "Start the car first.", can: "Bad data from the car", not_park: "Shift to P", moving: "The car has to stand", openpilot: "Switch cruise and driving assistance off", stopped: "Stopped, the cluster is back to normal", done: "Finished, the cluster is back to normal", no_answer: "The device does not answer, try again"},
  },
};

function clusterIconCard() {
  const text = CLUSTER_ICON_TEXT[LANG] || CLUSTER_ICON_TEXT.en, URL_ICONS = "/api/hyundai/icon-test", CODES = [1, 2, 3, 4, 5, 6, 7];
  const make = (tag, className = "", content = "") => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.textContent = content;
    if (tag === "button") node.type = "button";
    return node;
  };
  const card = make("section", "setting");
  card.id = "clusterIcons";
  card.style.cssText = "display:none";  // until the device says that this is an EV6
  const say = make("output"), all = make("button", "smallBtn", text.all), row = make("div");
  say.style.cssText = "display:block;min-height:1.6em;margin:10px 0;font-size:22px;font-weight:700";
  say.setAttribute("aria-live", "polite");
  row.style.cssText = "display:flex;flex-wrap:wrap;gap:8px;margin-top:10px";
  const single = CODES.map((code) => {
    const button = make("button", "smallBtn", String(code));
    button.onclick = () => void ask([code]);
    row.append(button);
    return button;
  });
  card.append(make("strong", "", text.title), make("p", "muted", text.badge), make("p", "muted", text.how), say, all, row);
  let value = null, busy = false, note = "", gone = 0;
  function draw() {
    const why = value?.unavailable, last = value?.last, running = last?.running === true;
    card.style.display = !value || why === "car" ? "none" : "";
    for (const button of [all, ...single]) { button.disabled = busy || Boolean(why); button.style.cssText = "min-height:52px;min-width:52px;font-weight:700"; }
    single.forEach((button, i) => button.setAttribute("aria-pressed", String(running && last.code === CODES[i])));
    all.textContent = running ? text.stop : text.all;
    all.onclick = () => void ask(running ? [] : CODES);
    say.textContent = note || (why ? text.why[why] || "" : running ? last.code ? text.now + last.code : text.gap : last ? text.why[last.reason] || "" : "");
  }
  async function call(body) {
    const response = await fetch(URL_ICONS, body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {cache: "no-store"});
    return response.json();
  }
  async function look() {
    if (busy || document.hidden) return;
    try { const found = await call(); if (!busy && found.ok) value = found; } catch { /* The next look may work. */ }
    draw();
  }
  async function ask(codes) {
    if (busy) return;
    busy = true; note = ""; draw();
    try {
      const answer = await call({codes});
      if (answer.ok) value = {...value, last: answer.last};
      else note = text.why[answer.error] || text.failed;
    } catch { note = text.failed; }
    busy = false; draw();
  }
  const clock = setInterval(() => { if (card.isConnected) { gone = 0; void look(); } else if (++gone > 6) clearInterval(clock); }, 400);
  void look();
  return card;
}
