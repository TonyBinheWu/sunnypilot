// Device health rendering. Null/stale readings stay unknown, including zero SOC.
export function healthValue(value,unit=''){return typeof value==='number'&&Number.isFinite(value)?`${value}${unit}`:'—';}
export function temperatureList(value){return Array.isArray(value)&&value.length?value.map(v=>healthValue(v,' °C')).join(' / '):'—';}
export function drivingHealth(info, valid, t) {
  const source = valid && ['usbGpu', 'internal', 'jetlink'].includes(info.driving_source) ? info.driving_source : null;
  const rows = [['drivingSource', t(source ? 'source_' + source : 'unknown')]];
  if (source === 'usbGpu') {
    rows.push(['bridgeInput', healthValue(info.egpu_bridge_w, ' W') + ' / ' +
      healthValue(Number.isFinite(info.egpu_bridge_mv) ? info.egpu_bridge_mv / 1000 : null, ' V')],
      ['gpuPpt', healthValue(info.egpu_ppt_w, ' W')], ['gpuWorker', healthValue(info.egpu_worker_percent, ' %')],
      ['gpuAllocated', healthValue(info.egpu_used_mib, ' MiB')],
      ['gpuAveragePower', healthValue(info.egpu_smu_w, ' W')],
      ['gpuHotspot', healthValue(info.egpu_hotspot_c, ' °C')],
      ['socketInput', healthValue(info.socket_input_w, ' W')],
      ['socketReserve', healthValue(info.socket_reserve_pct, ' %')]);
  }
  return rows;
}
export function powerSeries(info, domain = 'bridge') {
  const {bridge_history_at: times, bridge_history_mv: mv} = info;
  const ceiling = {bridge: 105, smu: 90, socket: 126}[domain];
  if (!Number.isFinite(ceiling)) return null;
  const watts = info[domain + '_history_w'];
  if (![times, watts, mv].every(Array.isArray) || times.length < 2 || times.length > 32 ||
      times.length !== watts.length || times.length !== mv.length) return null;
  if (!times.every(Number.isFinite)) return null;
  const span = times.at(-1) - times[0];
  if (!(span > 0 && span <= 300)) return null;
  const points = [], values = [];
  let lastTime = null;
  for (let i = 0; i < times.length; i++) {
    if ((i && times[i] <= times[i-1]) || !Number.isFinite(mv[i]) || mv[i] < 11900 || mv[i] > 16000) return null;
    if (domain !== 'bridge' && watts[i] === null) continue;
    if (!Number.isFinite(watts[i]) || watts[i] < 0 || watts[i] > ceiling ||
        (domain === 'bridge' && (watts[i] === 0 || watts[i] === ceiling))) return null;
    points.push({x: 5 + 290 * (times[i] - times[0]) / span, y: 65 - 60 * watts[i] / ceiling,
                 gap: i > 0 && (watts[i-1] === null || times[i] - times[i-1] > 15)});
    lastTime = times[i];
    values.push(watts[i]);
  }
  if (values.length < 2) return null;
  return {points, min: Math.min(...values), max: Math.max(...values), lastTime,
          low: domain === 'bridge' ? Math.min(...mv) / 1000 : null, span: Math.round(span)};
}

function powerChart(el, info, t, date, domain, key) {
  const series = powerSeries(info, domain);
  if (!series) return null;
  const box = el('div', undefined, 'workspace-muted');
  const title = t(key) + ' · ' + series.span + ' s · ' + series.min + '–' + series.max + ' W' +
    (series.low === null ? '' : ' · ' + series.low + ' V min');
  box.append(el('small', title));
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 300 70');
  svg.setAttribute('width', '100%');
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', title);
  const path = document.createElementNS(svg.namespaceURI, 'path');
  path.setAttribute('fill', 'none');
  path.setAttribute('stroke', 'currentColor');
  path.setAttribute('stroke-width', '2');
  path.setAttribute('d', series.points.map(({x,y,gap},i) => (gap || !i ? 'M' : 'L') + x + ',' + y).join(' '));
  svg.append(path);
  for (const {x,y} of series.points) {
    const dot = document.createElementNS(svg.namespaceURI, 'circle');
    dot.setAttribute('cx', x);
    dot.setAttribute('cy', y);
    dot.setAttribute('r', 2);
    dot.setAttribute('fill', 'currentColor');
    svg.append(dot);
  }
  box.append(svg, el('small', date(series.lastTime)));
  return box;
}

const expanded=new Set();
export function deviceHealth(container,{devices,t,el,date,onOpen}){
 const grid=el('div',undefined,'health-grid');container.append(grid);
 for(const d of devices.filter(x=>x.state==='paired')){
  const info=d.health||{},valid=d.health_fresh&&info.health_valid,card=el('article',undefined,'workspace-card health-card');
  const heading=el('div',undefined,'health-card-heading'),name=el('h2',d.name),open=el('button',t('deviceSettings'),'workspace-save');open.type='button';open.addEventListener('click',()=>onOpen(d));const title=el('div');title.append(name,el('small',t(valid?'connected':d.health_fresh?'stale':'offline'),'workspace-muted'));heading.append(title,open);card.append(heading);
  card.append(el('p',[info.device_model||info.hardware||'FormosaPilot',info.vehicle_brand,(info.vehicle_platform||info.soc_vehicle_model),info.vehicle_powertrain==='unknown'?null:info.vehicle_powertrain].filter(Boolean).join(' · '),'workspace-muted'));
  const dl=el('dl',undefined,'device-details');
  const field=(title,value)=>dl.append(el('dt',t(title)),el('dd',value));
  field('info_vehicle_vin',info.vehicle_vin||'—');
  field('vehicleSoc',d.health_fresh&&info.soc_status==='available'?healthValue(info.vehicle_soc_percent,' %'):t(!d.health_fresh?'stale':info.soc_status==='unsupported'?(info.soc_detection?'tractionSocUnverified':'socUnsupported'):'unknown'));
  if(info.aux_soc_status){field('auxSoc',d.health_fresh&&info.aux_soc_status==='available'?healthValue(info.aux_soc_percent,' %'):t('aux_'+info.aux_soc_status));field('auxVoltage',d.health_fresh&&info.aux_soc_status==='available'?healthValue(info.aux_battery_voltage,' V'):'—');}
  field('cpu',valid?temperatureList(info.cpu_temperatures):'—');field('gpu',valid?temperatureList(info.gpu_temperatures):'—');field('deviceTemperature',valid?healthValue(info.max_temp_c,' °C'):'—');
  const gpuStatus=!valid?'unknown':info.egpu_status||'unknown';
  field('egpu',gpuStatus==='available'?healthValue(info.egpu_temp_c,' °C'):t('egpu_'+gpuStatus));
  if(gpuStatus==='available')field('egpuMemory',healthValue(info.egpu_memory_temp_c,' °C'));
  for(const [key,value] of drivingHealth(info,valid,t))field(key,value);
  card.append(dl);
  if(valid) for(const [domain,key] of [['socket','socketHistory'],['bridge','bridgeHistory'],['smu','smuHistory']]){
    const chart=powerChart(el,info,t,date,domain,key);
    if(chart)card.append(chart);
  }
  const sensors=el('details',undefined,'health-sensors');sensors.open=expanded.has(d.id);sensors.addEventListener('toggle',()=>{if(sensors.open)expanded.add(d.id);else expanded.delete(d.id);});sensors.append(el('summary',t('allSensors')));const list=el('dl',undefined,'device-details');
  for(const key of ['memory_temp_c','dsp_temp_c','intake_temp_c','exhaust_temp_c','gnss_temp_c','bottom_soc_temp_c','pmic_temperatures','modem_temperatures'])list.append(el('dt',t('info_'+key)),el('dd',valid&&info[key]!=null&&(!Array.isArray(info[key])||info[key].some(v=>typeof v==='number'))?(Array.isArray(info[key])?temperatureList(info[key]):healthValue(info[key],' °C')):t('sensorUnavailable')));
  (info.thermal_names||[]).forEach((name,index)=>list.append(el('dt',name),el('dd',valid?healthValue(info.thermal_values?.[index],' °C'):'—')));
  sensors.append(list);card.append(sensors,el('p',`${t('received')} ${date(d.health_received_at)}`,'workspace-muted'));grid.append(card);
 }
 if(!grid.childElementCount)grid.append(el('p',t('noDevices'),'workspace-empty'));
}
