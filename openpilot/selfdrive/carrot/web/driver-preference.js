const el = id => document.getElementById(id);
const phases = {idle:'尚未排程', waiting_park:'等待停車、關閉點火與正常溫度', waiting_power:'等待 Chestnut 連線且供電正常',
  learning:'正在讀取紀錄並學習', waiting_gpu:'等待駕駛模型釋放 eGPU', complete:'回放比較已完成', failed:'學習未完成'};
const errors = {no_matching_manual_data:'兩組行程找不到使用相同車型與模型的有效手動駕駛片段',
  insufficient_manual_examples:'有效手動跟車或煞停樣本不足', unfinished_route:'行程未寫入完成',
  too_many_segments:'單次最多可分析 360 個片段，請減少行程', select_distinct_routes:'請選 1 至 8 趟學習行程，另選一趟回放',
  already_queued:'已有排程', route_unavailable:'行程已不存在', worker_failed:'工作程序中止', job_timed_out:'分析超時'};
const training = new Set();
let heldout = '', offset = 0, pending = false, loading = false, initialized = false, lastResult = '';
function text(tag, value, parent) {
  const node = document.createElement(tag);
  node.textContent = value;
  parent.append(node);
  return node;
}
function controls() {
  el('start').disabled = pending || !heldout || !training.size || training.size > 8;
  el('cancel').hidden = !pending;
  for (const input of el('routes').querySelectorAll('input')) {
    input.disabled = pending || (input.type === 'checkbox' ? input.value === heldout : training.has(input.value));
  }
}
async function request(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw Error(errors[data.error] || data.error || response.statusText);
  return data;
}
async function routes() {
  if (loading || offset === null) return;
  loading = true;
  try {
    const page = await request('/api/dashcam/routes?limit=20&segment_limit=1&offset=' + offset);
    for (const route of page.routes) {
      const row = el('routes').insertRow();
      row.insertCell().textContent = route.route;
      for (const type of ['checkbox','radio']) {
        const choice = document.createElement('input');
        choice.type = type;
        choice.name = type;
        choice.value = route.route;
        choice.setAttribute('aria-label', (type === 'radio' ? '回放 ' : '學習 ') + route.route);
        choice.onchange = () => {
          if (type === 'radio') heldout = choice.value;
          else if (choice.checked) training.add(choice.value);
          else training.delete(choice.value);
          controls();
        };
        row.insertCell().append(choice);
      }
    }
    offset = page.nextOffset;
    el('more').hidden = offset === null;
    controls();
  } finally { loading = false; }
}
function render(result) {
  const key = JSON.stringify(result);
  if (key === lastResult) return;
  lastResult = key;
  el('results').hidden = !result;
  const box = el('comparison');
  box.replaceChildren();
  if (!result) return;
  text('p', '回放行程 ' + result.testRoute + ' · ' + result.backend, box);
  for (const r of result.reports) {
    text('h3', r.car + ' · ' + r.model, box);
    text('p', '學習資料有 ' + r.trainGaps + ' 個穩定跟車時窗、' + r.trainStops + ' 次煞停。', box);
    if (r.gapCount) text('p', '跟車時距中位數：小模型 ' + r.gapPredicted.toFixed(2) + ' 秒，你實際 ' +
      r.gapActual.toFixed(2) + ' 秒。' + r.gapCount + ' 個回放時窗，平均絕對誤差 ' + r.gapMAE.toFixed(2) + ' 秒。', box);
    else text('p', '這組行程缺少可比較的穩定跟車樣本。', box);
    if (!r.stopEvents.length) { text('p', '這組行程缺少可比較的正常煞停樣本。', box); continue; }
    if (r.pairedStops) text('p', '兩種預測都有抓到減速的 ' + r.pairedStops + ' 次煞停，時機平均誤差：大模型 ' +
      r.largeMAE.toFixed(2) + ' 秒，小模型輔助後 ' + r.assistedMAE.toFixed(2) + ' 秒。', box);
    text('p','開始減速距離停穩的秒數；數字越大，代表越早減速。',box);
    const table = document.createElement('table');
    box.append(table);
    const head = table.createTHead().insertRow();
    for (const title of ['片段','大模型','小模型輔助後','你實際']) text('th', title, head);
    for (const event of r.stopEvents) {
      const row = table.insertRow();
      row.insertCell().textContent = event.segment.split('--').pop() + ' · ' + event.stopTime.toFixed(1) + ' s';
      for (const k of ['large','assisted','actual']) row.insertCell().textContent = event[k] === null ? '未觀測到' : event[k].toFixed(1) + ' 秒';
    }
  }
}
function show(state) {
  pending = state.pending;
  const live = state.online;
  if (live) {
    el('online').disabled = false;
    el('online').checked = live.enabled;
    el('onlineStatus').textContent = ({off:'已關閉', waiting_drive:'已開啟，等待點火', observing:'行車觀察中，資料合格且運算有餘裕時更新',
      failed:'行車學習程序中止，可關閉再開啟重試'})[live.phase] || '';
    const result = [];
    if (live.car) result.push(live.car + ' · ' + live.model + '，已學習 ' + live.gaps + ' 組跟車、' + live.stops + ' 次煞停');
    if (live.lastGap) result.push('最近跟車預測 ' + live.lastGap.predicted.toFixed(2) + ' 秒，實際 ' + live.lastGap.actual.toFixed(2) + ' 秒');
    if (live.lastStop) {
      const timing = k => live.lastStop[k] == null ? '未觀測到' : '停穩前 ' + live.lastStop[k].toFixed(1) + ' 秒';
      result.push('最近煞停：大模型 ' + timing('large') + '，輔助後 ' + timing('assisted') + '，實際 ' + timing('actual'));
    }
    if (live.readError) result.push('學習紀錄讀取失敗');
    if (live.scoredGaps) result.push('先預測再學習的 ' + live.scoredGaps + ' 組跟車，時距平均誤差 ' + live.gapMAE.toFixed(2) + ' 秒');
    if (live.scoredStops) {
      result.push('已評估 ' + live.scoredStops + ' 次煞停，其中 ' + live.pairedStops + ' 次可比較兩個模型的減速時機');
      if (live.pairedStops) result.push('減速時機平均誤差：原模型 ' + live.largeMAE.toFixed(2) + ' 秒，加上個人偏好後 ' +
        live.assistedMAE.toFixed(2) + ' 秒');
    }
    el('onlineResult').textContent = result.join('。');
  }
  el('status').textContent = [phases[state.phase], state.testRoute, errors[state.error] || state.error].filter(Boolean).join(' · ');
  render(state.last);
  controls();
}
async function action(body) {
  el('start').disabled = el('cancel').disabled = true;
  try { show(await request('/api/dashcam/driver-preference',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})); }
  catch (e) { el('status').textContent = e.message; }
  finally { el('cancel').disabled = false; controls(); }
}
async function refresh() {
  if (document.hidden || window.frameElement && !window.frameElement.getClientRects().length) return;
  try {
    if (!initialized) { await routes(); initialized = true; }
    show(await request('/api/dashcam/driver-preference'));
  } catch(e) { el('status').textContent = e.message; }
}
el('more').onclick = () => routes().catch(e => { el('status').textContent = e.message; });
el('start').onclick = () => action({training:[...training],test:heldout});
el('cancel').onclick = () => action({cancel:true});
el('online').onchange = async () => {
  const enabled = el('online').checked;
  el('online').disabled = true;
  try { show(await request('/api/dashcam/driver-preference',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({learnOnroad:enabled})})); }
  catch (e) { el('online').checked = !enabled; el('onlineStatus').textContent = e.message; }
  finally { el('online').disabled = false; }
};
async function poll() { await refresh(); setTimeout(poll, 4000); }
poll();
