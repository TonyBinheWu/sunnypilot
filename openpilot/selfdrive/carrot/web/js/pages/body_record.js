"use strict";

// The guide of the recording of windows, mirrors, locks and the tailgate, see selfdrive/carrot/body_record.py. It only tells what to do, the device listens.
const BODY_RECORD_GROUPS = {windows: ["window_fl", "window_fr", "window_rl", "window_rr"], mirrors: ["mirrors"], locks: ["locks"], tailgate: ["tailgate"]};
const BODY_RECORD_TEXT = {
  "zh-tw": {
    title: "車身動作錄製", help: "你照提示操作，車機記下車子送出的訊號。只記錄，不會控制車子。車子要發動、在 P 檔停妥。",
    groups: {windows: "車窗（四扇，升和降）", mirrors: "後照鏡（收起和打開）", locks: "車門鎖（上鎖和解鎖）", tailgate: "尾門（打開和關上）"},
    items: {window_fl: "左前車窗", window_fr: "右前車窗", window_rl: "左後車窗", window_rr: "右後車窗", mirrors: "後照鏡", locks: "車門鎖", tailgate: "尾門"},
    moves: {window: ["降到底", "升到頂"], mirrors: ["收起來", "打開"], locks: ["上鎖", "解鎖"], tailgate: ["打開", "關上"]},
    care: {window: "先把車窗關好再開始。手和物品離開車窗。", mirrors: "用車上的收折按鈕，不要用手扳。", locks: "先解鎖再開始。用車門上的鎖鍵，不要用遙控器或手機。", tailgate: "先關好再開始。等尾門完全停住才按。後面不要站人。"},
    all: "全部錄一次（約 6 分鐘）", one: "錄這項", file: "下載紀錄檔", end: "結束", redo: "重做這項", skip: "我的車沒有",
    done: n => `做完了（第 ${n} 次，共 3 次）`, step: (i, n) => `第 ${i} 項，共 ${n} 項`, quiet: "先不要碰任何東西", left: s => `再等 ${s} 秒`, hearing: "記錄中…", saving: "比對中…", starting: "正在啟動…",
    status: {found: "找到訊號", half: "有反應，分不出方向", none: "這條線上沒有", skipped: "車子沒有", empty: "還沒錄", now: "錄製中", ok: "已錄好", wait: "等候"},
    note: "「找到」表示三次來回都有同一個訊號跟著變，沒操作時不變。紀錄檔只有車子訊號，沒有影像、位置和車身號碼。", where: "訊號位置",
    why: {car_off: "請先發動車子。", already_running: "已經在錄製。", not_running: "錄製已經結束。", not_listening: "收不到車子訊號，請確認車子已發動。", not_parked: "車子要在 P 檔停妥，已暫停。", moved: "車子動過或離開 P 檔，這一項從頭再做。", wait: "太快了，做完動作再按。", failed: "沒有成功，請再試一次。", lost: "車機沒有回應。"},
  },
  zh: {
    title: "车身动作录制", help: "你照提示操作，车机记下车子发出的信号。只记录，不会控制车子。车子要启动、在 P 挡停稳。",
    groups: {windows: "车窗（四扇，升和降）", mirrors: "后视镜（收起和打开）", locks: "车门锁（上锁和解锁）", tailgate: "尾门（打开和关上）"},
    items: {window_fl: "左前车窗", window_fr: "右前车窗", window_rl: "左后车窗", window_rr: "右后车窗", mirrors: "后视镜", locks: "车门锁", tailgate: "尾门"},
    moves: {window: ["降到底", "升到顶"], mirrors: ["收起来", "打开"], locks: ["上锁", "解锁"], tailgate: ["打开", "关上"]},
    care: {window: "先把车窗关好再开始。手和物品离开车窗。", mirrors: "用车上的折叠按钮，不要用手掰。", locks: "先解锁再开始。用车门上的锁键，不要用遥控器或手机。", tailgate: "先关好再开始。等尾门完全停住才按。后面不要站人。"},
    all: "全部录一次（约 6 分钟）", one: "录这项", file: "下载记录文件", end: "结束", redo: "重做这项", skip: "我的车没有",
    done: n => `做完了（第 ${n} 次，共 3 次）`, step: (i, n) => `第 ${i} 项，共 ${n} 项`, quiet: "先不要碰任何东西", left: s => `再等 ${s} 秒`, hearing: "记录中…", saving: "比对中…", starting: "正在启动…",
    status: {found: "找到信号", half: "有反应，分不出方向", none: "这条线上没有", skipped: "车子没有", empty: "还没录", now: "录制中", ok: "已录好", wait: "等候"},
    note: "“找到”表示三次来回都有同一个信号跟着变，没操作时不变。记录文件只有车子信号，没有影像、位置和车架号。", where: "信号位置",
    why: {car_off: "请先启动车子。", already_running: "已经在录制。", not_running: "录制已经结束。", not_listening: "收不到车子信号，请确认车子已启动。", not_parked: "车子要在 P 挡停稳，已暂停。", moved: "车子动过或离开 P 挡，这一项从头再做。", wait: "太快了，做完动作再按。", failed: "没有成功，请再试一次。", lost: "车机没有回应。"},
  },
  ko: {
    title: "차체 동작 녹화", help: "안내대로 조작하면 차가 보내는 신호를 기록합니다. 기록만 하며 차를 제어하지 않습니다. 시동을 켜고 P단에 세워 두세요.",
    groups: {windows: "창문 (네 개, 올림과 내림)", mirrors: "사이드미러 (접기와 펴기)", locks: "문 잠금 (잠금과 해제)", tailgate: "테일게이트 (열기와 닫기)"},
    items: {window_fl: "왼쪽 앞 창문", window_fr: "오른쪽 앞 창문", window_rl: "왼쪽 뒤 창문", window_rr: "오른쪽 뒤 창문", mirrors: "사이드미러", locks: "문 잠금", tailgate: "테일게이트"},
    moves: {window: ["끝까지 내리기", "끝까지 올리기"], mirrors: ["접기", "펴기"], locks: ["잠그기", "잠금 해제"], tailgate: ["열기", "닫기"]},
    care: {window: "먼저 창문을 닫고 시작하세요. 손과 물건을 창문에서 떼세요.", mirrors: "차의 접이 버튼을 쓰고 손으로 접지 마세요.", locks: "먼저 잠금을 풀고 시작하세요. 리모컨이나 휴대폰이 아닌 문 안쪽 버튼을 쓰세요.", tailgate: "먼저 닫고 시작하세요. 완전히 멈춘 뒤 누르세요. 뒤에 사람이 없어야 합니다."},
    all: "모두 녹화 (약 6분)", one: "이 항목 녹화", file: "기록 파일 받기", end: "끝내기", redo: "이 항목 다시", skip: "내 차에 없음",
    done: n => `완료 (3번 중 ${n}번째)`, step: (i, n) => `${n}개 중 ${i}번째 항목`, quiet: "잠시 아무것도 만지지 마세요", left: s => `${s}초 더`, hearing: "기록 중…", saving: "비교 중…", starting: "시작하는 중…",
    status: {found: "신호 찾음", half: "반응은 있으나 방향 구분 안 됨", none: "이 배선에는 없음", skipped: "차에 없음", empty: "녹화 전", now: "녹화 중", ok: "녹화됨", wait: "대기"},
    note: "\"신호 찾음\"은 세 번 왕복 모두 같은 신호가 따라 바뀌고 조작이 없으면 바뀌지 않았다는 뜻입니다. 기록 파일에는 차 신호만 있고 영상, 위치, 차대번호는 없습니다.", where: "신호 위치",
    why: {car_off: "먼저 시동을 거세요.", already_running: "이미 녹화 중입니다.", not_running: "녹화가 끝났습니다.", not_listening: "차 신호가 없습니다. 시동을 확인하세요.", not_parked: "P단에 세워야 합니다. 일시 정지했습니다.", moved: "차가 움직였거나 P단을 벗어나 이 항목을 처음부터 합니다.", wait: "너무 빠릅니다. 동작을 마친 뒤 누르세요.", failed: "실패했습니다. 다시 시도하세요.", lost: "기기가 응답하지 않습니다."},
  },
  en: {
    title: "Body movement recording", help: "Follow the steps while the device notes what the car sends. It only records and never controls the car. The car has to be on and parked in P.",
    groups: {windows: "Windows (all four, up and down)", mirrors: "Mirrors (fold and unfold)", locks: "Door locks (lock and unlock)", tailgate: "Tailgate (open and close)"},
    items: {window_fl: "Front left window", window_fr: "Front right window", window_rl: "Rear left window", window_rr: "Rear right window", mirrors: "Mirrors", locks: "Door locks", tailgate: "Tailgate"},
    moves: {window: ["all the way down", "all the way up"], mirrors: ["fold", "unfold"], locks: ["lock", "unlock"], tailgate: ["open", "close"]},
    care: {window: "Close the window before you begin. Keep hands and things away from it.", mirrors: "Use the folding button of the car, do not fold them by hand.", locks: "Unlock before you begin. Use the button on the door, not the key or the phone.", tailgate: "Close it before you begin. Press only when it has stopped. Nobody may stand behind the car."},
    all: "Record everything (about 6 minutes)", one: "Record this", file: "Download the recording", end: "End", redo: "Repeat this item", skip: "My car has none",
    done: n => `Done (${n} of 3)`, step: (i, n) => `Item ${i} of ${n}`, quiet: "Do not touch anything yet", left: s => `${s} s more`, hearing: "Recording…", saving: "Comparing…", starting: "Starting…",
    status: {found: "Signal found", half: "Reacts, direction unclear", none: "Not on this harness", skipped: "Car has none", empty: "Not recorded", now: "Recording", ok: "Recorded", wait: "Waiting"},
    note: "\"Signal found\" means that the same signal followed all three times there and back and was still otherwise. The file holds only signals of the car, no pictures, no place and no vehicle number.", where: "Place of the signals",
    why: {car_off: "Start the car first.", already_running: "A recording is already running.", not_running: "The recording is over.", not_listening: "Nothing heard from the car. Is it on?", not_parked: "The car has to stand in P. Paused.", moved: "The car moved or left P, this item starts over.", wait: "Too fast. Press after the movement.", failed: "That did not work, try again.", lost: "The device does not answer."},
  },
};

// Where a signal is, for the one who reads the recording: bus, message and bit
function bodySignal(signal) {
  return `${signal.bus} · 0x${signal.address.toString(16).toUpperCase()} · ${signal.bit}`;
}

function bodyRecordCard() {
  const text = BODY_RECORD_TEXT[LANG] || BODY_RECORD_TEXT.en, kind = item => item.startsWith("window") ? "window" : item;
  const make = (tag, className, content = "", press) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.textContent = content;
    if (press) { node.type = "button"; node.onclick = press; }
    return node;
  };
  const card = make("section", "setting remote-move body-record");
  card.id = "bodyRecord";
  const say = make("p", "remote-move-say"), body = make("div", "remote-move-body");
  say.setAttribute("role", "status");
  card.append(make("strong", "", text.title), make("p", "muted", text.help), say, body);

  let value = null, busy = false, looking = false, missed = 0, notice = "", noticeUntil = 0, drawn = "", gone = 0, readyAt = 0;
  const row = (name, status, tone, press) => {
    const line = make("div", "body-record-row"), end = make("span", "", text.status[status] || status);
    end.dataset.tone = tone || "";
    line.append(make("b", "", name), end);
    if (press) { const key = make("button", "", text.one, press); key.disabled = busy || !value?.onroad; key.setAttribute("aria-label", `${name}，${text.one}`); line.append(key); }
    return line;
  };
  const tone = result => result === "found" ? "good" : result === "half" || result === "none" ? "warn" : "";

  function idle() {
    const results = value?.results || {}, any = Object.keys(results).length > 0, rows = [];
    if (any) for (const item of value.items) rows.push(row(text.items[item], results[item]?.result || "empty", tone(results[item]?.result), () => void ask({action: "start", items: [item]})));
    else for (const [group, items] of Object.entries(BODY_RECORD_GROUPS)) rows.push(row(text.groups[group], "empty", "", () => void ask({action: "start", items})));
    const all = make("button", "remote-move-start", text.all, () => void ask({action: "start"}));
    all.disabled = busy || !value?.onroad;
    body.replaceChildren(...rows, all);
    if (!any) return;
    if (value.file) { const link = make("a", "body-record-file", text.file); link.href = "/api/body_record/file"; link.download = "body-record.json"; body.append(link); }
    const details = make("details", ""), lines = Object.entries(results).filter(([, r]) => r.signals?.length).map(([item, r]) => make("p", "", `${text.items[item]}：${r.signals.map(bodySignal).join("，")}`));
    if (lines.length) { details.append(make("summary", "", text.where), ...lines); body.append(details); }
    body.append(make("p", "muted", text.note));
  }
  function guide(wait) {
    const item = value.item, moves = text.moves[kind(item)], half = value.done % 2, turn = Math.floor(value.done / 2) + 1, first = value.at === 0 && value.done === 0;
    const bar = make("div", "body-record-bar"), fill = make("i", "");
    fill.style.width = `${Math.round(100 * (value.at + value.done / (2 * value.times)) / value.plan.length)}%`;
    bar.append(fill);
    const quiet = first && wait > 0, done = make("button", "remote-move-start body-record-done", wait > 0 ? (quiet ? text.left(Math.ceil(wait)) : text.hearing) : text.done(turn), () => void ask({action: "done", item}));
    done.disabled = busy || wait > 0 || !value.logging || !value.parked;
    const keys = make("div", "body-record-keys");
    for (const [label, action] of [[text.redo, "redo"], [text.skip, "skip"], [text.end, "end"]]) {
      const key = make("button", "", label, () => void ask({action, item}));
      key.disabled = busy || (action !== "end" && !value.logging);
      keys.append(key);
    }
    body.replaceChildren(make("p", "muted", text.step(value.at + 1, value.plan.length)), bar,
      make("p", "body-record-move", quiet ? text.quiet : `${text.items[item]}：${moves[half]}`), make("p", "", text.care[kind(item)]), done, keys,
      ...value.plan.map((name, i) => row(text.items[name], i < value.at ? "ok" : i === value.at ? "now" : "wait", i < value.at ? "good" : "")));
  }
  function draw() {
    const now = performance.now();
    if (notice && now > noticeUntil) notice = "";
    const wait = Math.max(0, (readyAt - now) / 1000), active = value?.active && value.item;
    const trouble = missed > 3 ? text.why.lost : notice || (!value ? "" : value.saving ? text.saving : active ? (!value.logging ? text.starting : !value.parked ? text.why.not_parked : "") : value.onroad ? "" : text.why.car_off);
    if (say.textContent !== trouble) say.textContent = trouble;
    say.hidden = !trouble;
    // Buttons are made again only when something changed, otherwise a press could fall between two of them
    const state = JSON.stringify([value, busy, missed > 3, active ? Math.ceil(wait) : 0], (key, v) => key === "wait" ? undefined : v);
    if (state === drawn) return;
    drawn = state;
    if (!value) body.replaceChildren();
    else if (active) guide(missed > 3 ? 1 : wait);
    else if (value.saving || value.active) body.replaceChildren();
    else idle();
  }
  function take(found) {
    value = found;
    readyAt = found.active && typeof found.wait === "number" ? performance.now() + found.wait * 1000 : 0;
  }
  async function call(body) {
    const response = await fetch("/api/body_record", body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {cache: "no-store"});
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
    if (!missed) take(found);
    draw();
  }
  async function ask(message) {
    if (busy) return;
    busy = true; notice = ""; draw();
    try {
      const answer = await call(message);
      if (answer.ok) take(answer);
      else notice = text.why[answer.error] || text.why.failed;
    } catch { notice = text.why.failed; }
    noticeUntil = performance.now() + 6000;
    busy = false;
    draw();
    if (notice) void look();
  }
  let count = 0;
  const clock = setInterval(() => {
    if (!card.isConnected) { if (++gone > 20) clearInterval(clock); return; }
    gone = 0;
    if (document.hidden) return;
    // Seldom while nothing runs
    if (value?.active || value?.saving || count++ % 8 === 0) void look();
    else draw();
  }, 400);
  void look();
  return card;
}
