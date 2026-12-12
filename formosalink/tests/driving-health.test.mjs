import test from 'node:test';
import assert from 'node:assert/strict';
import {drivingHealth, powerSeries} from '../web/health-ui.js';

test('show the actual source, hide stale worker counters and preserve unknown readings', () => {
  const info = {driving_source: 'usbGpu', egpu_worker_percent: 0, egpu_bridge_w: 75, egpu_bridge_mv: 12480};
  const rows = valid => Object.fromEntries(drivingHealth(info, valid, key => key));
  assert.equal(rows(true).bridgeInput, '75 W / 12.48 V');
  assert.equal(rows(true).gpuWorker, '0 %');
  assert.equal(rows(true).gpuAllocated, '—');
  assert.equal(rows(true).socketReserve, '—');
  info.egpu_smu_w = 58;
  info.socket_input_w = 93;
  info.socket_reserve_pct = 38;
  assert.equal(rows(true).gpuAveragePower, '58 W');
  assert.equal(rows(true).socketInput, '93 W');
  assert.equal(rows(true).socketReserve, '38 %');
  assert.deepEqual(rows(false), {drivingSource: 'unknown'});
  info.driving_source = 'internal';
  assert.deepEqual(rows(true), {drivingSource: 'source_internal'});
});

test('upstream and SMU gaps do not acquire bridge voltage, power or timestamp', () => {
  const info = {bridge_history_at: [0, 5, 10, 15], bridge_history_mv: [12100, 12100, 12100, 12100],
    bridge_history_w: [61, 64, 62, 65], smu_history_w: [55, null, 47, null], socket_history_w: [78, 83, 82, 85]};
  const smu = powerSeries(info, 'smu');
  assert.equal(smu.points.length, 2);
  assert.equal(smu.points[1].gap, true);
  assert.equal(smu.min, 47);
  assert.equal(smu.low, null);
  assert.equal(smu.lastTime, 10);
  assert.equal(powerSeries(info, 'socket').max, 85);
  assert.equal(powerSeries(info, 'bridge').max, 65);
  for (const invalid of [[null, null, null, 20], [91, 40, 42, 44], [true, 40, 42, 44], [], undefined]) {
    assert.equal(powerSeries({...info, smu_history_w: invalid}, 'smu'), null);
  }
});


test('history preserves actual sample spacing and breaks disconnected segments', () => {
  const data = {bridge_history_at: [10, 15, 45], bridge_history_w: [70, 82, 66], bridge_history_mv: [12000, 12500, 12100]};
  const series = powerSeries(data);
  assert.equal(series.span, 35);
  assert.equal(series.low, 12);
  assert.equal(series.points[2].gap, true);
  assert.equal(series.points[1].gap, false);
  for (const times of [[10, 10, 45], [10, 5, 45], [10], [10, 15, 500], ['10', 15, 45]]) {
    assert.equal(powerSeries({...data, bridge_history_at: times}), null);
  }
});
