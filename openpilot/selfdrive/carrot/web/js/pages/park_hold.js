"use strict";

// Whether the parking computer of the EV6 can be asked to be quiet, a test in P without any movement. The same as in the cockpit, see selfdrive/car/park_probe.py.
// The page only asks, the device and the Panda decide.
const PARK_HOLD_TEXT = {
  "zh-tw": {
    title: "停車電腦測試", badge: "車子不會動",
    how: "請先正常發動，坐在車上、P 檔、繫安全帶、關好車門。請停車電腦暫停不到 1 秒再恢復，全程約 10 秒。車子不會動，也不會碰方向盤和煞車。",
    said: "回答",
    start: "開始測試", running: "測試中", stop: "停止", on: "打開測試功能", off: "關閉測試功能", ask_on: "要打開停車電腦測試嗎？要熄火再發動才會生效。",
    saved: "已儲存，請熄火再發動。", failed: "沒有成功，請再試一次。",
    why: {off: "測試功能還沒打開。", piggyback: "「方向燈送出方式」要先改成「搭載發送（EV6）」。", offroad: "車子要先發動。", restart: "已打開，熄火再發動後生效。", unknown: "還沒認出車子，發動後再試。", no_answer_device: "車機沒有回應，請再試一次。",
      can: "車輛訊號不正常", silent: "收不到停車電腦的訊號", openpilot: "先關閉輔助駕駛", not_park: "要在 P 檔", moving: "車子要停著", gas: "不要踩油門", belt: "請繫安全帶", door: "請關好車門", parking: "原車自動停車在使用中", lamp: "請關閉方向燈",
      hands: "手不要轉方向盤", fault: "方向機回報故障，請熄火再發動", stays: "停車電腦沒有恢復，請熄火再發動，先不要再測", stopped: "已停止", too_soon: "請等 20 秒再測一次", quiet: "停車電腦可以暫停，也恢復了。下一步可以做手機移車", refused: "停車電腦拒絕暫停", no_answer: "停車電腦沒有回答", goes_on: "停車電腦答應了，但還在送訊號"},
  },
  zh: {
    title: "停车电脑测试", badge: "车子不会动",
    how: "请先正常启动，坐在车上、P 挡、系安全带、关好车门。请停车电脑暂停不到 1 秒再恢复，全程约 10 秒。车子不会动，也不会碰方向盘和刹车。",
    said: "回答",
    start: "开始测试", running: "测试中", stop: "停止", on: "打开测试功能", off: "关闭测试功能", ask_on: "要打开停车电脑测试吗？要熄火再启动才会生效。",
    saved: "已保存，请熄火再启动。", failed: "没有成功，请再试一次。",
    why: {off: "测试功能还没打开。", piggyback: "转向灯发送方式要先改成“搭载发送（EV6）”。", offroad: "车子要先启动。", restart: "已打开，熄火再启动后生效。", unknown: "还没认出车子，启动后再试。", no_answer_device: "车机没有回应，请再试一次。",
      can: "车辆信号不正常", silent: "收不到停车电脑的信号", openpilot: "先关闭辅助驾驶", not_park: "要在 P 挡", moving: "车子要停着", gas: "不要踩油门", belt: "请系安全带", door: "请关好车门", parking: "原车自动停车在使用中", lamp: "请关闭转向灯",
      hands: "手不要转方向盘", fault: "转向机报告故障，请熄火再启动", stays: "停车电脑没有恢复，请熄火再启动，先不要再测", stopped: "已停止", too_soon: "请等 20 秒再测一次", quiet: "停车电脑可以暂停，也恢复了。下一步可以做手机移车", refused: "停车电脑拒绝暂停", no_answer: "停车电脑没有回答", goes_on: "停车电脑答应了，但还在发信号"},
  },
  ko: {
    title: "주차 컴퓨터 시험", badge: "차는 움직이지 않습니다",
    how: "평소처럼 시동을 걸고 차에 앉아 P단, 안전벨트 착용, 문을 닫으세요. 주차 컴퓨터를 1초 미만 멈췄다가 되돌리며 약 10초 걸립니다. 차는 움직이지 않고 핸들과 브레이크도 건드리지 않습니다.",
    said: "대답",
    start: "시험 시작", running: "시험 중", stop: "중지", on: "시험 기능 켜기", off: "시험 기능 끄기", ask_on: "주차 컴퓨터 시험을 켤까요? 시동을 껐다 켜야 적용됩니다.",
    saved: "저장했습니다. 시동을 껐다 켜세요.", failed: "실패했습니다. 다시 시도하세요.",
    why: {off: "시험 기능이 꺼져 있습니다.", piggyback: "방향지시등 송신 방식을 먼저 \"피기백 (EV6)\"으로 바꾸세요.", offroad: "먼저 시동을 거세요.", restart: "켰습니다. 시동을 껐다 켜면 적용됩니다.", unknown: "차량을 아직 인식하지 못했습니다.", no_answer_device: "장치가 응답하지 않습니다. 다시 시도하세요.",
      can: "차량 신호가 비정상입니다", silent: "주차 컴퓨터 신호가 없습니다", openpilot: "먼저 주행 보조를 끄세요", not_park: "P단에서만 가능합니다", moving: "차가 멈춰 있어야 합니다", gas: "가속 페달을 밟지 마세요", belt: "안전벨트를 매세요", door: "문을 닫으세요", parking: "순정 자동 주차 사용 중", lamp: "방향지시등을 끄세요",
      hands: "핸들에서 손을 떼세요", fault: "조향 장치 고장입니다. 시동을 껐다 켜세요", stays: "주차 컴퓨터가 돌아오지 않았습니다. 시동을 껐다 켜고 더 시험하지 마세요", stopped: "중지됨", too_soon: "20초 뒤에 다시 시험하세요", quiet: "주차 컴퓨터가 멈췄다가 돌아왔습니다. 다음 단계로 갈 수 있습니다", refused: "주차 컴퓨터가 거부했습니다", no_answer: "주차 컴퓨터가 대답하지 않았습니다", goes_on: "주차 컴퓨터가 수락했지만 계속 신호를 보냅니다"},
  },
  en: {
    title: "Parking computer test", badge: "The car does not move",
    how: "Start the car as usual and sit in it: P, belt on, doors closed. The parking computer is asked to be quiet for less than 1 second and then to go on, about 10 seconds in all. The car does not move, steering and brakes are left alone.",
    said: "Answer",
    start: "Start test", running: "Testing", stop: "Stop", on: "Switch the test on", off: "Switch the test off", ask_on: "Switch the parking computer test on? It takes effect after the car was turned off and on.",
    saved: "Saved. Turn the car off and on again.", failed: "That did not work, try again.",
    why: {off: "The test is switched off.", piggyback: "Set the turn signal send mode to Piggyback (EV6) first.", offroad: "Start the car first.", restart: "Switched on, takes effect after the car was turned off and on.", unknown: "The car is not recognized yet.", no_answer_device: "The device does not answer, try again.",
      can: "Bad data from the car", silent: "Nothing heard from the parking computer", openpilot: "Switch driving assistance off first", not_park: "Shift to P first", moving: "The car has to stand", gas: "Do not press the gas pedal", belt: "Fasten the seat belt", door: "Close all doors", parking: "The car's own parking is active", lamp: "Turn off the turn signal",
      hands: "Keep your hands off the wheel", fault: "The steering reports a fault, turn the car off and on", stays: "The parking computer did not come back. Turn the car off and on and do not test again", stopped: "Stopped", too_soon: "Wait 20 seconds before the next test", quiet: "The parking computer went quiet and came back. Moving by phone can be built on that", refused: "The parking computer refuses to be quiet", no_answer: "The parking computer did not answer", goes_on: "The parking computer agreed but goes on sending"},
  },
};

// What the computer said, as it came. A screenshot has to show it
function parkSaid(last, text) {
  if (!last?.said?.length) return "";
  return `${text.said}：${last.said.join(" ")}` + (last.way ? `（${last.way}）` : "");
}

function parkHoldCard() {
  const text = PARK_HOLD_TEXT[LANG] || PARK_HOLD_TEXT.en, URL_TEST = "/api/parking/hold-test";
  const make = (tag, className, content = "") => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.textContent = content;
    if (tag === "button") node.type = "button";
    return node;
  };
  const write = (node, value) => { if (node.textContent !== value) node.textContent = value; };
  const card = make("section", "setting remote-move");
  card.id = "parkHold";
  card.style.cssText = "display:none;flex-direction:column;gap:12px";  // hidden until the device says that this is an EV6
  const head = make("div", "remote-move-head"), say = make("p", "remote-move-say"), body = make("div", "remote-move-body");
  head.append(make("strong", "", text.title), make("span", "remote-move-note", text.badge));
  say.setAttribute("role", "status");
  const said = make("p", "muted"), start = make("button", "remote-move-start", text.start), toggle = make("button", "remote-move-turn");
  body.append(make("p", "muted", text.how), said, start, toggle);
  card.append(head, say, body);

  let value = null, busy = false, looking = false, missed = 0, notice = "", gone = 0;
  function draw() {
    const why = missed > 3 ? "no_answer_device" : value?.unavailable, last = value?.last, running = last?.running === true;
    card.style.display = !value || why === "car" ? "none" : "flex";
    const good = last?.reason === "quiet";
    start.disabled = busy || Boolean(why);
    write(start, running ? text.stop : text.start);
    start.onclick = () => void ask(running ? "stop" : "start");
    // Only the switch itself can be changed here, and not while a test runs
    toggle.hidden = running || why === "unknown" || missed > 3;
    toggle.disabled = busy;
    write(toggle, why === "off" ? text.on : text.off);
    toggle.onclick = () => void turn(why === "off");
    say.dataset.tone = notice || why || running || !last ? "plain" : good ? "go" : "stop";
    write(say, notice || (why ? text.why[why] || why : running ? text.running : !last ? "" : text.why[last.reason] || text.failed));
    write(said, why ? "" : parkSaid(last, text));
  }
  async function call(body) {
    const response = await fetch(URL_TEST, body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {cache: "no-store"});
    return response.json();
  }
  async function look() {
    if (busy || looking) return;
    looking = true;
    let found = null;
    try { found = await call(); } catch { /* The next look may work. */ }
    looking = false;
    missed = found?.ok === true ? 0 : missed + 1;
    if (busy) return;  // a button was pressed meanwhile, its answer is newer
    if (!missed) value = found;
    draw();
  }
  async function ask(action) {
    if (busy) return;
    busy = true; notice = ""; draw();
    try {
      const answer = await call({action});
      if (answer.ok) value = {...value, last: answer.last};
      else notice = text.why[answer.error] || text.failed;
    } catch { notice = text.failed; }
    busy = false;
    draw();
  }
  async function turn(on) {
    if (on && !confirm(text.ask_on)) return;
    busy = true; draw();
    try { await setParam("CanfdParkSteer", on ? 1 : 0); notice = text.saved; } catch { notice = text.failed; }
    busy = false;
    draw();
  }
  const clock = setInterval(() => {
    if (!card.isConnected) { if (++gone > 4) clearInterval(clock); return; }
    gone = 0;
    if (!document.hidden) void look();
  }, 500);
  void look();
  return card;
}
