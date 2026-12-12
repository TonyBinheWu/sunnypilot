from types import SimpleNamespace

from openpilot.common.driving_source import ModelTransition


class Bus(dict):
  def __init__(self):
    super().__init__(modelV2=SimpleNamespace(actionModelSource='unknown'))
    self.valid, self.logMonoTime = {}, {}

  def send(self, t, value):
    self['modelV2'].actionModelSource = value
    self.valid['modelV2'] = True
    self.logMonoTime['modelV2'] = round(t * 1e9)


def test_confirm_only_real_fresh_transitions():
  transition, bus = ModelTransition(), Bus()
  assert not transition.update(True, bus, 1.)
  for t, value, show in [(1., 'internal', False), (1.1, 'usbGpu', False), (1.15, 'internal', True),
                         (2., 'internal', True), (4.16, 'internal', False), (5., 'usbGpu', False),
                         (5.6, 'internal', False), (6., 'usbGpu', False), (6.1, 'jetlink', False), (6.2, 'internal', False)]:
    bus.send(t, value)
    assert transition.update(True, bus, t) is show


def test_stale_duplicate_invalid_and_ignition_boundaries():
  transition, bus = ModelTransition(), Bus()
  bus.send(1., 'usbGpu')
  assert not transition.update(True, bus, 1.)
  bus.send(1., 'internal')
  assert not transition.update(True, bus, 1.)
  bus.send(2., 'usbGpu')
  transition.update(True, bus, 2.)
  transition.update(False, bus, 2.)
  bus.send(2.1, 'internal')
  assert not transition.update(True, bus, 2.1)
  bus.send(3., 'usbGpu')
  transition.update(True, bus, 3.)
  bus.send(3.1, 'internal')
  assert transition.update(True, bus, 3.1)
  assert not transition.update(True, bus, 3.3)
  bus.valid['modelV2'] = False
  assert not transition.update(True, bus, 3.11)


def test_compact_label_hides_missing_or_old_readings():
  from openpilot.common.driving_source import compact_label
  sample = (5., {'egpu_worker_percent': 36., 'egpu_bridge_w': 67., 'egpu_used_mib': 3072})
  assert compact_label(sample, 6.) == 'eGPU 36% 3.0G IN 67W'
  assert compact_label(sample, 7.) is compact_label(sample, 4.) is compact_label(None, 6.) is None
  del sample[1]['egpu_used_mib']
  assert compact_label(sample, 6.) == 'eGPU 36% IN 67W'


def test_independent_power_domains(tmp_path):
  import json
  from openpilot.common.driving_source import compact_label, worker_metrics
  path = tmp_path / 'metrics.json'
  def metric(now=5.5):
    return worker_metrics(now, path=path, alive=lambda pid: pid == 8)
  row = {'at': 5., 'pid': 8, 'arch': 'gfx1200', 'bridge_w': 67, 'bridge_mv': 13000, 'ppt_w': 90, 'worker_busy': 36,
             'total_bytes': 8 << 30, 'free_bytes': 5 << 30, 'smu_avg_w': 62, 'hotspot_c': 65, 'memory_c': 67}
  path.write_text(json.dumps(row))
  assert 'socket_reserve_pct' not in metric()[1]
  assert compact_label(metric(), 6.) == 'eGPU 36% 3.0G 62W'
  row.update(socket_uw=93_000_000, socket_rating_w=150)
  path.write_text(json.dumps(row))
  assert metric()[1]['socket_input_w'] == 93.
  assert compact_label(metric(), 6.) == 'eGPU 36% 3.0G 62W R38%'
  assert metric(7.) is None
  for invalid in ({'socket_rating_w': 120}, {'socket_uw': 105_000_000}, {'hotspot_c': 90}, {'smu_avg_w': True}):
    path.write_text(json.dumps({**row, **invalid}))
    assert metric() is None
