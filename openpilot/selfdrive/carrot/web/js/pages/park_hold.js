"use strict";

// Whether the EV6 gives control of its parking system, a test in P without any movement. The same test as in the cockpit, see selfdrive/car/park_hold.py.
// The page only asks, the device and the Panda decide.
const PARK_HOLD_TEXT = {
  "zh-tw": {
    title: "停車控制權測試", badge: "車子不會動",
    how: "請先正常發動，坐在車上、P 檔、繫安全帶、關好車門，手不要轉方向盤。約 50 秒，不會換檔。可能會感覺到煞車踏板在動。",
    step: "第", tries: "中斷次數", clean: "沒有中斷", found: "可以用手機移車了", quiet: "停車電腦", quiet_why: {quiet: "願意安靜", refused: "拒絕安靜", no_answer: "沒有回答", goes_on: "沒有安靜", stopped: "沒有測完"},
    start: "開始測試", running: "測試中", stop: "停止", on: "打開測試功能", off: "關閉測試功能", ask_on: "要打開停車控制權測試嗎？要熄火再發動才會生效。",
    saved: "已儲存，請熄火再發動。", failed: "沒有成功，請再試一次。", answered: "有回應", silent: "沒有回應", partial: "只有一部分回應",
    names: {steering: "方向機", brake: "煞車", brake_hold: "煞車保持", f5: "0xF5", 60: "0x60", "2b5": "0x2B5"},
    why: {off: "測試功能還沒打開。", piggyback: "「方向燈送出方式」要先改成「搭載發送（EV6）」。", offroad: "車子要先發動。", restart: "已打開，熄火再發動後生效。", unknown: "還沒認出車子，發動後再試。", no_answer_device: "車機沒有回應，請再試一次。",
      can: "車輛訊號不正常", silent: "收不到停車電腦的訊號", openpilot: "先關閉輔助駕駛", not_park: "要在 P 檔", moving: "車子要停著", gas: "不要踩油門", belt: "請繫安全帶", door: "請關好車門", parking: "原車自動停車在使用中", lamp: "請關閉方向燈",
      hands: "手不要轉方向盤", fault: "方向機回報故障，請熄火再發動", no_answer: "車子沒有回應", stays: "車子沒有恢復原狀，請熄火再發動，先不要再測", stopped: "已停止", breaks: "車子會一直中斷，還不能用手機移車。請把這個畫面截圖給我們", done: "車子有回應，也恢復原狀了"},
  },
  zh: {
    title: "停车控制权测试", badge: "车子不会动",
    how: "请先正常启动，坐在车上、P 挡、系安全带、关好车门，手不要转方向盘。约 50 秒，不会换挡。可能会感觉到刹车踏板在动。",
    step: "第", tries: "中断次数", clean: "没有中断", found: "可以用手机移车了", quiet: "停车电脑", quiet_why: {quiet: "愿意安静", refused: "拒绝安静", no_answer: "没有回答", goes_on: "没有安静", stopped: "没有测完"},
    start: "开始测试", running: "测试中", stop: "停止", on: "打开测试功能", off: "关闭测试功能", ask_on: "要打开停车控制权测试吗？要熄火再启动才会生效。",
    saved: "已保存，请熄火再启动。", failed: "没有成功，请再试一次。", answered: "有回应", silent: "没有回应", partial: "只有一部分回应",
    names: {steering: "转向机", brake: "刹车", brake_hold: "刹车保持", f5: "0xF5", 60: "0x60", "2b5": "0x2B5"},
    why: {off: "测试功能还没打开。", piggyback: "转向灯发送方式要先改成“搭载发送（EV6）”。", offroad: "车子要先启动。", restart: "已打开，熄火再启动后生效。", unknown: "还没认出车子，启动后再试。", no_answer_device: "车机没有回应，请再试一次。",
      can: "车辆信号不正常", silent: "收不到停车电脑的信号", openpilot: "先关闭辅助驾驶", not_park: "要在 P 挡", moving: "车子要停着", gas: "不要踩油门", belt: "请系安全带", door: "请关好车门", parking: "原车自动停车在使用中", lamp: "请关闭转向灯",
      hands: "手不要转方向盘", fault: "转向机报告故障，请熄火再启动", no_answer: "车子没有回应", stays: "车子没有恢复原状，请熄火再启动，先不要再测", stopped: "已停止", breaks: "车子会一直中断，还不能用手机移车。请把这个画面截图给我们", done: "车子有回应，也恢复原状了"},
  },
  ko: {
    title: "주차 제어권 시험", badge: "차는 움직이지 않습니다",
    how: "평소처럼 시동을 걸고 차에 앉아 P단, 안전벨트 착용, 문을 닫고 핸들에서 손을 떼세요. 약 50초이며 변속하지 않습니다. 브레이크 페달이 움직이는 느낌이 있을 수 있습니다.",
    step: "단계", tries: "끊김 횟수", clean: "끊김 없음", found: "휴대폰으로 차를 움직일 수 있습니다", quiet: "주차 컴퓨터", quiet_why: {quiet: "조용해짐", refused: "거부", no_answer: "응답 없음", goes_on: "계속 송신", stopped: "시험 안 끝남"},
    start: "시험 시작", running: "시험 중", stop: "중지", on: "시험 기능 켜기", off: "시험 기능 끄기", ask_on: "주차 제어권 시험을 켤까요? 시동을 껐다 켜야 적용됩니다.",
    saved: "저장했습니다. 시동을 껐다 켜세요.", failed: "실패했습니다. 다시 시도하세요.", answered: "응답", silent: "응답 없음", partial: "일부만 응답했습니다",
    names: {steering: "조향", brake: "브레이크", brake_hold: "브레이크 유지", f5: "0xF5", 60: "0x60", "2b5": "0x2B5"},
    why: {off: "시험 기능이 꺼져 있습니다.", piggyback: "방향지시등 송신 방식을 먼저 \"피기백 (EV6)\"으로 바꾸세요.", offroad: "먼저 시동을 거세요.", restart: "켰습니다. 시동을 껐다 켜면 적용됩니다.", unknown: "차량을 아직 인식하지 못했습니다.", no_answer_device: "장치가 응답하지 않습니다. 다시 시도하세요.",
      can: "차량 신호가 비정상입니다", silent: "주차 컴퓨터 신호가 없습니다", openpilot: "먼저 주행 보조를 끄세요", not_park: "P단에서만 가능합니다", moving: "차가 멈춰 있어야 합니다", gas: "가속 페달을 밟지 마세요", belt: "안전벨트를 매세요", door: "문을 닫으세요", parking: "순정 자동 주차 사용 중", lamp: "방향지시등을 끄세요",
      hands: "핸들에서 손을 떼세요", fault: "조향 장치 고장입니다. 시동을 껐다 켜세요", no_answer: "차량이 응답하지 않았습니다", stays: "원래 상태로 돌아가지 않았습니다. 시동을 껐다 켜고 더 시험하지 마세요", stopped: "중지됨", breaks: "차가 계속 끊습니다. 아직 휴대폰으로 움직일 수 없습니다. 이 화면을 캡처해 보내 주세요", done: "차량이 응답했고 원래 상태로 돌아갔습니다"},
  },
  en: {
    title: "Parking control test", badge: "The car does not move",
    how: "Start the car as usual and sit in it: P, belt on, doors closed, hands off the wheel. About 50 seconds, it does not shift. You may feel the brake pedal move.",
    step: "Step", tries: "Breaks", clean: "none", found: "The car can now be moved by phone", quiet: "Parking computer", quiet_why: {quiet: "goes quiet", refused: "refuses", no_answer: "no answer", goes_on: "goes on", stopped: "not finished"},
    start: "Start test", running: "Testing", stop: "Stop", on: "Switch the test on", off: "Switch the test off", ask_on: "Switch the parking control test on? It takes effect after the car was turned off and on.",
    saved: "Saved. Turn the car off and on again.", failed: "That did not work, try again.", answered: "Answered", silent: "No answer", partial: "Only some answered",
    names: {steering: "steering", brake: "brakes", brake_hold: "brake hold", f5: "0xF5", 60: "0x60", "2b5": "0x2B5"},
    why: {off: "The test is switched off.", piggyback: "Set the turn signal send mode to Piggyback (EV6) first.", offroad: "Start the car first.", restart: "Switched on, takes effect after the car was turned off and on.", unknown: "The car is not recognized yet.", no_answer_device: "The device does not answer, try again.",
      can: "Bad data from the car", silent: "Nothing heard from the parking computer", openpilot: "Switch driving assistance off first", not_park: "Shift to P first", moving: "The car has to stand", gas: "Do not press the gas pedal", belt: "Fasten the seat belt", door: "Close all doors", parking: "The car's own parking is active", lamp: "Turn off the turn signal",
      hands: "Keep your hands off the wheel", fault: "The steering reports a fault, turn the car off and on", no_answer: "The car did not answer", stays: "The car did not go back to normal. Turn it off and on and do not test again", stopped: "Stopped", breaks: "The car keeps letting go and cannot be moved by phone yet. Please send us a screenshot of this", done: "The car answered and went back to normal"},
  },
};

// One line for each distance: who let go how often. This is what a screenshot has to show
function parkTries(last, text) {
  const lines = (last?.tries || []).map((one) => {
    const broken = Object.entries(one.breaks || {}).map(([name, count]) => `${text.names[name] || name} ${count}`);
    for (const name of one.silent || []) broken.push(`${text.names[name] || name} ${text.silent}`);
    return `+${one.ahead}：${one.clean ? text.clean : broken.join(", ") || "—"}`;
  });
  return [lines.length ? `${text.tries}　${lines.join("；")}` : "", last?.quiet ? `${text.quiet}：${text.quiet_why[last.quiet] || last.quiet}` : ""].filter(Boolean).join("。");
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
  const tries = make("p", "muted"), answers = make("p", "remote-move-line"), start = make("button", "remote-move-start", text.start), toggle = make("button", "remote-move-turn");
  body.append(make("p", "muted", text.how), answers, tries, start, toggle);
  card.append(head, say, body);

  let value = null, busy = false, looking = false, missed = 0, notice = "", gone = 0;
  function draw() {
    const why = missed > 3 ? "no_answer_device" : value?.unavailable, last = value?.last, running = last?.running === true;
    card.style.display = !value || why === "car" ? "none" : "flex";
    const names = Object.keys(text.names), got = names.filter((name) => Number.isFinite(last?.answers?.[name]));
    const good = last?.reason === "done" && last.ahead > 0;
    start.disabled = busy || Boolean(why);
    write(start, running ? text.stop : text.start);
    start.onclick = () => void ask(running ? "stop" : "start");
    // Only the switch itself can be changed here, and not while a test runs
    toggle.hidden = running || why === "unknown" || missed > 3;
    toggle.disabled = busy;
    write(toggle, why === "off" ? text.on : text.off);
    toggle.onclick = () => void turn(why === "off");
    say.dataset.tone = notice || why || running || !last ? "plain" : good ? "go" : "stop";
    write(say, notice || (why ? text.why[why] || why : running ? `${text.running} ${last.step || 1}/${last.steps || 5}` : !last ? "" : good ? `${text.why.done}。${text.found}` : last.reason === "done" ? text.partial : text.why[last.reason] || text.failed));
    write(tries, why ? "" : parkTries(last, text));
    const missing = names.filter((name) => !got.includes(name));
    write(answers, why || !last || running ? "" : `${text.answered} ${got.length}/${names.length}` + (missing.length ? `・${text.silent}: ${missing.map((name) => text.names[name]).join(", ")}` : ""));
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
