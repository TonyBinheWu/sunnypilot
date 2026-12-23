import json
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.carrot.server.services import vehicle_info as vi


def drive(log, seconds, kind, start=0., speed=20.):
  for i in range(int(seconds * 10) + 1):
    log.add(start + i / 10, speed, kind)
  return start + seconds


def test_the_mode_decides_where_a_distance_counts():
  assert vi.assisted(True, True, True, False) == 'both'
  assert vi.assisted(False, True, True, False) == 'longitudinal'
  assert vi.assisted(True, False, False, False) == 'lateral'
  assert vi.assisted(True, False, True, True) == 'both'  # the car's own cruise
  assert vi.assisted(True, False, True, False) == 'lateral'  # accelerator pressed
  assert vi.assisted(False, False, False, True) is None


def test_totals_and_last_trip_survive_a_restart(tmp_path):
  path = tmp_path / 'd.json'
  log = vi.DistanceLog(path)
  log.session(11)
  t = drive(log, 10, None)
  t = drive(log, 10, 'both', t)
  drive(log, 10, 'longitudinal', t)
  log.save()
  log = vi.DistanceLog(path)      # the server restarts during the trip
  log.session(11)
  drive(log, 10, 'lateral', 100.)
  value = log.snapshot()
  assert value['driving'] and value['last']['driven'] == pytest.approx(.8, abs=.01)
  assert value['total'] == pytest.approx({'assisted': .6, 'both': .2, 'longitudinal': .2, 'lateral': .2}, abs=.01)
  log.session(0)
  log = vi.DistanceLog(path)
  assert not log.snapshot()['driving'] and log.snapshot()['last']['driven'] == pytest.approx(.8, abs=.01)
  log.session(12)
  drive(log, 2, None)             # 40 m in the garage
  log.session(0)
  assert log.snapshot()['last']['driven'] == pytest.approx(.8, abs=.01)


def test_gaps_repeats_and_damaged_files_add_nothing(tmp_path):
  path = tmp_path / 'd.json'
  path.write_text('{"total": {"both": "x", "lateral": -4}, "last": 3, "level": 7, "trip_id": "a"}')
  log = vi.DistanceLog(path)
  log.session(5)
  log.add(1., 30., 'both')
  log.add(1., 30., 'both')
  log.add(60., 30., 'both')
  log.add(60.1, float('nan'), 'both')
  log.add(60.2, 30., 'both')
  assert log.total == dict.fromkeys(('driven', 'both', 'longitudinal', 'lateral'), 0.)
  assert log.level is None


def test_a_level_belongs_to_the_car_that_reported_it(tmp_path):
  log = vi.DistanceLog(tmp_path / 'd.json')
  log.observe('A', 0.)
  assert log.level is None        # 0 is what cars without a gauge publish
  log.observe('A', .5)
  log.observe('A', 0.)
  assert log.level == .5
  log.observe('B', 0.)
  assert log.level is None


class Messages(dict):
  def __init__(self, stamp, updated, **values):
    super().__init__(values)
    self.updated = {k: k in updated for k in ('carState', 'carControl', 'deviceState', 'peripheralState')}
    self.valid = dict.fromkeys(self.updated, True)
    self.logMonoTime = dict.fromkeys(self.updated, int(stamp * 1e9))


def test_live_messages(tmp_path):
  info = vi.VehicleInfo(tmp_path / 'd.json')
  for i in range(101):
    t = i / 10
    sm = Messages(t, ('carState', 'deviceState', 'peripheralState'), carState=NS(vEgo=20., fuelGauge=0.),
                  carControl=NS(latActive=True, longActive=True, enabled=True), deviceState=NS(started=True, startedMonoTime=9),
                  peripheralState=NS(voltage=12500))
    if i > 50:
      sm.logMonoTime['carControl'] = int(5e9)   # controls stopped publishing
    info.update(sm, t)
  assert info.volts == pytest.approx(12.5)
  assert info.log.trip['driven'] == pytest.approx(200, abs=3) and 98 < info.log.trip['both'] < 112
  info.update(Messages(11., ('peripheralState',), peripheralState=NS(voltage=0)), 11.)
  assert info.volts == pytest.approx(12.5)


@pytest.mark.parametrize('name,flag,kind', [('KIA_EV6', 'EV', 'electric'), ('KIA_K8_HEV_1ST_GEN', 'HYBRID', 'hybrid'), ('HYUNDAI_CUSTIN_1ST_GEN', None, 'fuel')])
def test_powertrain(name, flag, kind):
  from opendbc.car.hyundai.values import CAR, HyundaiFlags
  assert vi.powertrain(NS(brand='hyundai', flags=int(CAR[name].config.flags) | (HyundaiFlags[flag] if flag else 0), transmissionType='automatic')) == kind
  assert vi.powertrain(NS(brand='toyota', flags=0, transmissionType='automatic')) == 'fuel'
  assert vi.powertrain(NS(brand='gm', flags=0, transmissionType='direct')) == 'electric'


def test_charge_read_at_the_start_is_marked(tmp_path):
  info = vi.VehicleInfo(tmp_path / 'd.json')
  info.kind, info.identity = 'electric', 'KIA_EV6'
  assert info.snapshot()['level'] is None and not info.snapshot()['level_at_start']
  for level, shown in ((.6, 60), (None, None)):
    info.battery_path.write_text(json.dumps({'car': 'KIA_EV6', 'level': level}))
    assert info.snapshot()['level'] == shown and info.snapshot()['level_at_start']
  info.identity = 'KIA_EV9'
  assert not info.snapshot()['level_at_start']
