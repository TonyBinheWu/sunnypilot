from types import SimpleNamespace
from unittest.mock import Mock
import sys

import numpy as np
import pytest

from openpilot.selfdrive.modeld import yolo_tw_gpu as gpu
from openpilot.selfdrive.modeld.yolo_tw_shadow import MS, ReplayRouter, Shadow, annotate


@pytest.mark.parametrize('device', ['', 'CPU', 'QCOM', 'AMD'])
def test_no_gpu_no_import(monkeypatch, device):
  monkeypatch.setitem(sys.modules, 'tinygrad', None)
  assert gpu.for_chestnut(SimpleNamespace(device=device), 1, 1, (), parked_and_power_ok=lambda: True) is None


def test_requires_usb_owner(monkeypatch):
  class Devices(dict):
    DEFAULT = 'AMD'

  dev = Devices(AMD=SimpleNamespace(is_usb=lambda: False))
  monkeypatch.setitem(sys.modules, 'tinygrad', SimpleNamespace(Device=dev))
  adapter = SimpleNamespace(device='AMD', frames=object())
  build = Mock()
  monkeypatch.setattr(gpu, 'build', build)
  assert gpu.for_chestnut(adapter, 4, 4, (4, 4, 2), parked_and_power_ok=lambda: True) is None
  build.assert_not_called()
  dev['AMD'].is_usb = lambda: True
  power = Mock(return_value=False)
  assert gpu.for_chestnut(adapter, 4, 4, (4, 4, 2), parked_and_power_ok=power) is None
  build.assert_not_called()
  power.return_value = True
  detect = gpu.for_chestnut(adapter, 4, 4, (4, 4, 2), parked_and_power_ok=power)
  detect(adapter.frames)
  with pytest.raises(RuntimeError):
    detect(object())
  power.return_value = False
  with pytest.raises(RuntimeError):
    detect(adapter.frames)
  build.return_value.assert_called_once_with(adapter.frames)


def observe(shadow, i, *, elapsed=2, primary=20, healthy=True, calibration='a'):
  stamp = i * 50*MS
  ticks = iter([0, elapsed*MS, elapsed*MS, 2*elapsed*MS])
  return shadow.observe(frame=i, eof=stamp, published=stamp+primary*MS, deadline=stamp+50*MS,
                        resident='pair', image=None, calibration=calibration, healthy=healthy, clock=lambda: next(ticks))


def test_priority_and_cadence():
  road, cone = Mock(return_value=[]), Mock(return_value=[])
  s = Shadow({'road': road, 'construction': cone}, {'road': 4, 'construction': 10})
  assert observe(s, 1, primary=36)['skip'] == 'late'
  assert observe(s, 2, primary=32)['skip'] == 'budget'
  assert observe(s, 2, primary=30)['cost_ms'] == {'road': 2}
  assert observe(s, 2)['skip'] == 'duplicate'
  assert observe(s, 3)['skip'] == 'cadence'
  assert observe(s, 4)['cost_ms'] == {'road': 2, 'construction': 2}
  cone.assert_called_once_with('pair')
  assert road.call_count == 2


@pytest.mark.parametrize('cause', ['offline', 'detector_fault', 'overrun'])
def test_fault_latches(cause):
  road = Mock(return_value=[], side_effect=RuntimeError() if cause == 'detector_fault' else None)
  s = Shadow({'road': road}, {'road': 5})
  assert observe(s, 1, elapsed=30, healthy=cause != 'offline')['skip'] == cause
  assert observe(s, 3) == {'skip': 'offline'}
  assert road.call_count == int(cause != 'offline')


def test_budget():
  s = Shadow({'road': Mock()}, {'road': 30})
  assert observe(s, 1)['skip'] == 'budget'
  s.detectors['road'].assert_not_called()


def test_image_only_trends():
  old = annotate([('motorcycle', (.2, .5, .1, .2))], None, [])
  objects = [('motorcycle', (.3, .5, .1, .2)), ('car', (.1, .5, .2, .2)), ('truck', (.45, .5, .3, .2))]
  assert annotate(objects, None, old)[0]['trend'] == 'motorcycle_in_image_gap'
  assert 'trend' not in annotate(objects, None, old+old)[0]
  assert 'trend' not in annotate(objects[:1], None, old)[0]
  assert annotate([('traffic light', (.5, .3, .1, .1))], None, [])[0]['lamp'] == 'unknown'


@pytest.mark.parametrize('frame,calib,trend', [(3, 'a', True), (3, 'b', False), (5, 'a', False)])
def test_person_history(frame, calib, trend):
  road = Mock(side_effect=[[('person', (.2, .5, .1, .2))], [('person', (.3, .5, .1, .2))]])
  s = Shadow({'road': road}, {'road': 4})
  observe(s, 1)
  assert ('trend' in observe(s, frame, calibration=calib)['observations'][0]) == trend


def test_machinery_and_cone_separate():
  rows = np.array([[320, 320, 64, 64, .9, k] for k in [6, 6, 8, 9]])
  assert [name for name, _ in gpu.construction_boxes(rows)] == ['cone', 'machinery']


def test_recorded_targets_exclude_unobserved_samples():
  from tools.dual_track.yolo_tw import longitudinal_summary
  row = dict(recorded_a_target=-1., cost_ms={'road': 1}, observations=[{'trend': 'person_toward_image_center'}])
  report = longitudinal_summary([row, dict(row, cost_ms={}), dict(row, recorded_a_target=0.)])
  assert report == {'person_toward_image_center': {'samples': 2, 'negative': 1, 'mean_mps2': -.5}}


@pytest.mark.parametrize('channel,expected', [(2, 'red'), (1, 'green')])
def test_signal_color_on_same_exposure(channel, expected):
  image = np.zeros((100, 100, 3), np.uint8)
  image[44:52, 34:42, channel] = 255
  assert annotate([('traffic light', (.3, .4, .4, .2))], image, [])[0]['lamp'] == expected


def routed(session, i, ok=True, spare=True, connected=True, elapsed=1, delay=20):
  t = i*50*MS
  ticks = iter([0, 0, 0, elapsed*MS] if session.gpu is not None else [0, elapsed*MS])
  return session.observe(upload=lambda: 'pair', primary_ok=ok, cpu_spare=spare, healthy=connected, frame=i,
                         eof=t, published=t+delay*MS, deadline=t+50*MS, calibration='a', image=object(), clock=lambda: next(ticks))


@pytest.mark.parametrize('cause', ['detector_fault', 'overrun', 'primary_unavailable', 'primary_late'])
def test_latched_fallback(cause):
  road, cpu = Mock(return_value=[]), Mock(return_value=[])
  if cause == 'detector_fault':
    road.side_effect = RuntimeError()
  factory = Mock(return_value=cpu)
  router = ReplayRouter(Shadow({'road': road}, {'road': 3}), factory)
  row = routed(router, 1, ok=cause != 'primary_unavailable', elapsed=30 if cause == 'overrun' else 1,
               delay=36 if cause == 'primary_late' else 20)
  assert row['skip'] == cause
  assert routed(router, 2, spare=False)['skip'] == 'cpu_unavailable'
  for i in (3, 4):
    assert routed(router, i)['skip'] == 'recovering'
  factory.assert_not_called()
  assert routed(router, 5)['fallback'] == cause
  assert routed(router, 6)['skip'] == 'cadence'
  assert routed(router, 7, connected=False)['skip'] == 'offline'
  assert routed(router, 8)['skip'] == 'offline'
  assert cpu.call_count == 1
  assert road.call_count == int(cause in ('detector_fault', 'overrun'))


def test_no_gpu_session_never_loads():
  create = Mock()
  router = ReplayRouter.start(create, connected=False)
  assert routed(router, 1)['skip'] == 'offline'
  create.assert_not_called()


@pytest.mark.parametrize('failure', ['cpu_fault', 'cpu_overrun'])
def test_failed_cpu_stops_both(failure):
  router = ReplayRouter.start(Mock(side_effect=RuntimeError()), connected=True)
  router.factory = Mock(return_value=Mock(return_value=[]), side_effect=RuntimeError() if failure == 'cpu_fault' else None)
  assert routed(router, 1)['skip'] == 'recovering'
  assert routed(router, 2)['skip'] == 'recovering'
  assert routed(router, 3, elapsed=201)['skip'] == failure
  assert routed(router, 4)['skip'] == 'offline'


@pytest.mark.parametrize('flag,expected', [(True, True), (lambda: True, True), (False, False), (lambda: False, False),
                                           (1, False), ('false', False), (None, False), (Mock(side_effect=OSError()), False)])
def test_usb_api_variants(monkeypatch, flag, expected):
  class Devices(dict):
    DEFAULT = 'AMD'

  backend = SimpleNamespace(is_usb=flag)
  monkeypatch.setitem(sys.modules, 'tinygrad', SimpleNamespace(Device=Devices(AMD=backend)))
  graph = Mock(return_value=Mock(return_value=[]))
  monkeypatch.setattr(gpu, '_graph', graph)
  adapter = SimpleNamespace(device='AMD', frames=object())
  detect = gpu.for_chestnut(adapter, 4, 4, (4, 4, 2), parked_and_power_ok=lambda: True)
  assert (detect is not None) == expected
  if expected:
    assert detect(adapter.frames) == []
    backend.is_usb = False
    with pytest.raises(RuntimeError):
      detect(adapter.frames)
    graph.return_value.assert_called_once_with(adapter.frames)
  else:
    graph.assert_not_called()
    with pytest.raises(RuntimeError):
      gpu.build(4, 4, 4, 4, 2)


@pytest.mark.parametrize('primary,budget,copy,expected', [
  (30.742, 3.259, 0, 'budget'), (30.742, 3.258, 0, 'road'), (31.743, 2.258, 0, 'budget'),
  (30, 3, 1.1, 'budget'), (30, 3, 4.1, 'overrun'), (30, 3, 1, 'road'),
  (35, 1, 0, 'budget'), (30, float('nan'), 0, 'budget'), (30, -1, 0, 'budget')])
def test_etcw_reserve(primary, budget, copy, expected):
  upload, road, wide = Mock(return_value='pair'), Mock(return_value=[]), Mock(return_value=[])
  s = Shadow({'road': road, 'wide': wide}, {'road': budget, 'wide': 2})
  ticks = iter([0, round(copy*MS), round(copy*MS), round((copy+2)*MS)])
  row = s.observe(frame=1, eof=50*MS, published=50*MS+round(primary*MS), deadline=100*MS, wide_frame=1, wide_eof=50*MS,
                  resident=None, upload=upload, calibration='a', image=None, healthy=True, clock=lambda: next(ticks))
  assert row.get('skip', 'road') == expected
  assert upload.called == (copy > 0 or expected == 'road')
  assert road.called == (expected == 'road')
  wide.assert_not_called()


def test_reserve_overrun_latches_even_before_35ms():
  s = Shadow({'road': Mock(return_value=[])}, {'road': 3})
  assert observe(s, 1, primary=30, elapsed=4.1)['skip'] == 'overrun'
  assert observe(s, 3)['skip'] == 'offline'


def test_measured_cost_expands_reservation():
  s = Shadow({'road': Mock(return_value=[])}, {'road': 2})
  assert observe(s, 1, primary=30, elapsed=3)['cost_ms'] == {'road': 3}
  assert observe(s, 3, primary=31)['skip'] == 'budget'
  assert observe(s, 4, primary=30)['cost_ms'] == {'road': 2}


def test_tight_budget_runs_only_one_graph():
  heads = {name: Mock(return_value=[]) for name in ('road', 'construction')}
  s = Shadow(heads, {'road': 1, 'construction': 1})
  assert observe(s, 1, primary=30, elapsed=1)['cost_ms'] == {'road': 1}
  assert observe(s, 3, primary=29, elapsed=1)['cost_ms'] == {'road': 1, 'construction': 1}


def test_staging_reservation_skips_copy_before_dispatch():
  upload = Mock()
  s = Shadow({'road': Mock(return_value=[])}, {'road': 3, 'upload': 1.1})
  result = s.observe(frame=1, eof=50*MS, published=80*MS, deadline=100*MS, calibration='a',
                     resident=None, upload=upload, image=None, healthy=True, clock=Mock())
  assert result['skip'] == 'budget'
  upload.assert_not_called()


def test_etcw_synthetic_timing_sweep():
  # Cycle two measured sets of median, P95 and maximum. Not a recorded timeline.
  primary_us = (30307, 30742, 31425, 30113, 30477, 31743)
  road, wide = Mock(return_value=[]), Mock(return_value=[])
  s = Shadow({'road': road, 'wide': wide}, {'road': 2.5, 'wide': 1, 'upload': .25})
  upload = Mock(return_value='pair')
  for i in range(1, 403):
    stamp = i*50*MS
    delay = primary_us[(i-1) % 6]*1000
    ticks = iter([0, 200000, 200000, 2200000])
    row = s.observe(frame=i, eof=stamp, published=stamp+delay, deadline=stamp+50*MS, wide_frame=i,
                    wide_eof=stamp, calibration='a', resident=None, upload=upload, image=None,
                    healthy=True, clock=lambda: next(ticks))
    if 'skip' in row:
      assert row['skip'] in ('budget', 'cadence')
    else:
      assert delay/MS + row['upload_ms'] + sum(row['cost_ms'].values()) <= 34
  assert 0 < upload.call_count == road.call_count <= 201
  wide.assert_not_called()
