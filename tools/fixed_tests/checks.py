#!/usr/bin/env python3
"""One question of the fixed tests, answered by the code of the tree on PYTHONPATH. Started by run.py, once for each version.

Every check takes the question and returns {'value': number, 'series': optional numbers that run.py compares between both versions}. It may
only use what the older version has as well, and says None where that version cannot answer.
"""
import json
import math
import os
import pickle
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np

STEP = .01  # s


def messages(path):
  from openpilot.tools.lib.logreader import LogReader
  return LogReader(str(path))


def rows(path, cache):
  """(CarParams, settings of the drive, one row per carState). Kept as a file, a log takes seconds to read."""
  if cache.exists() and cache.stat().st_mtime >= path.stat().st_mtime:
    return pickle.loads(cache.read_bytes())  # written by ourselves
  seen, result, cp, settings, model = {}, [], None, {}, None
  for e in messages(path):
    which = e.which()
    if which == 'initData':
      settings = {entry.key: bytes(entry.value) for entry in e.initData.params.entries}
    elif which == 'carParams' and cp is None:
      cp = e.carParams.as_builder().to_bytes()
    elif which == 'modelV2':
      m = e.modelV2
      model = {'frame': m.frameId, 'ay': list(m.acceleration.y), 'ox': list(m.orientation.x), 'oy': list(m.orientation.y)}
    elif which in ('carControl', 'liveParameters', 'controlsState'):
      seen[which] = getattr(e, which)
    elif which == 'carState' and len(seen) == 3 and model:
      c, p, control = e.carState, seen['liveParameters'], seen['carControl']
      result.append({'t': e.logMonoTime / 1e9, 'v': c.vEgo, 'a': c.aEgo, 'angle': c.steeringAngleDeg, 'wanted': seen['controlsState'].desiredCurvature,
                     'torque': control.actuators.torque, 'ned': list(control.orientationNED), 'turn': list(control.angularVelocity), 'roll': p.roll,
                     'offset': p.angleOffsetDeg, 'ratio': p.steerRatio, 'stiffness': p.stiffnessFactor, 'model': model})
  value = cp, settings, result
  temporary = cache.with_suffix(f'.{os.getpid()}')  # several checks may read the same log
  temporary.write_bytes(pickle.dumps(value))
  temporary.replace(cache)
  return value


# As the driver had them, so that a changed default does not look like better code
STEERING = ('NNFF', 'NNFFLite', 'LateralTorqueCustom', 'LateralTorqueKpV', 'LateralTorqueKiV', 'LateralTorqueKf', 'LateralTorqueKd',
            'LateralTorqueFriction', 'LateralTorqueAccelFactor', 'LowSpeedSteerReserve', 'KiaTaco2Torque', 'SteerSpeedBands', 'CustomSteerMax',
            'Ev6AngleServo', 'HkgPhase1Assist', 'SteerActuatorDelay', 'KiaTurnInAssist')


def apply_settings(settings):
  from openpilot.common.params import Params
  params, used = Params(), {}
  params.put('FingerPrints', repr({bus: {} for bus in range(8)}))
  for key in STEERING:
    if key in settings:
      text = settings[key].decode(errors='ignore')
      for convert in (int, float, lambda x: x == '1'):
        try:
          params.put(key, convert(text))
          used[key] = int(float(text))
          break
        except Exception:
          continue
  return used


class Column:
  """An EV6 steering column with the measured tables: what the wheel does with a torque."""
  def __init__(self, angle, stiffer=1.):
    from openpilot.selfdrive.controls.lib import ev6_angle_servo
    self.tables, self.angle, self.rate, self.stiffer = ev6_angle_servo, angle, 0., stiffer

  def update(self, torque, v, offset, roll):
    s = self.tables
    stiffness, viscous, friction = (s.interp(v, s.SPEEDS, table) * self.stiffer for table in (s.STIFFNESS, s.VISCOUS, s.FRICTION))
    net = torque - stiffness * (self.angle - offset) - s.ROLL * roll
    if abs(net) <= friction and abs(self.rate) < 3:
      self.rate = 0.
    else:
      self.rate += ((net - math.copysign(friction, self.rate if abs(self.rate) > 1 else net)) / viscous - self.rate) * .2
    self.angle += self.rate * STEP


def steering(q, folder):
  """The real torque controller and the real car controller drive a simulated steering column through a recorded stretch."""
  import pytest
  from opendbc.car import structs
  from opendbc.car.car_helpers import interfaces
  from opendbc.car.hyundai.tests.test_low_speed_steer_reserve import torque_fixture
  from opendbc.car.hyundai.tests.test_steering_handover_controller import step
  from opendbc.car.vehicle_model import VehicleModel
  from openpilot.cereal import car
  from openpilot.selfdrive.controls.lib.latcontrol_torque import LatControlTorque
  raw, settings, drive = rows(folder / q['log'], folder / (q['log'].replace('/', '_') + '.rows'))
  used = apply_settings(settings)
  with car.CarParams.from_bytes(raw) as p:
    cp = p.as_builder().as_reader()
  control, vehicle = LatControlTorque(cp, interfaces[cp.carFingerprint](cp)), VehicleModel(cp)
  patch = pytest.MonkeyPatch()
  try:
    model = structs.CarParams(brand='hyundai', carFingerprint=cp.carFingerprint, flags=int(cp.flags), steerControlType='torque',
                              wheelbase=cp.wheelbase, steerRatio=cp.steerRatio)
    model.lateralTuning.init('torque')
    can, cs, cc, table = torque_fixture(patch, enabled=bool(used.get('LowSpeedSteerReserve')), cp=model)
    table.update({key: value for key, value in used.items() if key != 'NNFF'})
    begin, end = q['from'], q['to']
    part = [r for r in drive if begin - 2 <= r['t'] - drive[0]['t'] <= end]
    column, waiting, out = Column(part[0]['angle'], q.get('stiffer', 1.)), [0.] * q.get('delay', 8), []
    for r in part:
      t, v = r['t'] - drive[0]['t'], r['v']
      vehicle.update_params(max(r['stiffness'], .1), r['ratio'])
      state = structs.CarState(vEgo=v, vEgoRaw=v, aEgo=r['a'], gearShifter='drive', canValid=True, steeringAngleDeg=float(column.angle),
                               steeringRateDeg=float(column.rate), wheelSpeeds={'fl': v, 'fr': v, 'rl': v, 'rr': v})
      told = NS(frameId=r['model']['frame'], orientation=NS(x=r['model']['ox'], y=r['model']['oy']), acceleration=NS(y=r['model']['ay']))
      torque = control.update(True, state, vehicle, NS(roll=r['roll'], angleOffsetDeg=r['offset']), False, r['wanted'],
                              NS(angularVelocity=r['turn'], orientationNED=r['ned'], latActive=True), False, told)[0]
      if t < begin:  # follow the real car first, so that every memory is filled
        torque, column.angle, column.rate = r['torque'], r['angle'], 0.
      cs.out, cc.actuators.torque = state, float(torque)
      sent = step(can, cs, cc)[0].torqueOutputCan / float(np.interp(v, [7, 11], [384, 330]))
      waiting.append(sent)
      sent = waiting.pop(0)
      if t < begin:
        continue
      column.update(sent, v, r['offset'], r['roll'])
      wanted = math.degrees(vehicle.get_steer_from_curvature(-r['wanted'], v, r['roll'])) + r['offset']
      out.append((wanted, column.angle, torque))
  finally:
    patch.undo()
  wanted, angle, torque = np.array(out).T
  late = 30  # the model asks for what has to be reached .3 s later
  error = angle - np.concatenate((np.full(late, wanted[0]), wanted[:-late]))
  value = {'rms': float(np.sqrt((error ** 2).mean())),
           'left': max(0., float(angle.max() - wanted.max())), 'right': max(0., float(wanted.min() - angle.min()))}[q.get('measure', 'rms')]
  return {'value': value, 'series': [round(float(x), 4) for x in torque[::5]]}


def lines(q, folder):
  """s in which a lane change over a line would be let go although it is solid (wrong 'crossable'), or held although it is dashed ('held')."""
  side, begin, end = q['side'], q['from'], q['to']
  try:
    from openpilot.selfdrive.controls.lib.desire_lib.lane_guard import LineWatch
    watch = LineWatch()
  except ImportError:
    watch = None
  start, free, last, count = None, 0, None, 0
  for e in messages(folder / q['log']):
    if e.which() != 'carState':
      continue
    now = e.logMonoTime * 1e-9
    start = now if start is None else start
    if last is not None and now - last < .045:
      continue
    last, code = now, getattr(e.carState, side + 'LaneLine')
    if watch is not None:
      watch.update(code, now)
      crossable = watch.reason(now) == ''
    else:
      crossable = code % 10 in (0, 5)  # LaneLineCheck 1
    if begin <= now - start <= end:
      count += 1
      free += crossable == (q['measure'] == 'crossable')
  return {'value': free * .05 if count else None}


def behind(q, folder):
  """% of the moments with the car's own blind spot warning in which the corner radars would not have held a lane change back."""
  try:
    from opendbc.car import structs
    from opendbc.car.hyundai.rear_scan import RearScanTracker
    from openpilot.selfdrive.controls.lib.desire_lib.lane_guard import RearGuard
  except ImportError:
    return {'value': None}
  tracker, guard, state, last, warned, missed = RearScanTracker(q.get('acan', 1), q.get('ecan', 0), ev6=True), RearGuard(), None, 0., 0, 0
  for e in messages(folder / q['log']):
    now = e.logMonoTime * 1e-9
    if e.which() == 'carState':
      state = e.carState
    elif e.which() == 'can' and state is not None:
      tracker.update([(e.logMonoTime, [(c.address, c.dat, c.src) for c in e.can if c.src < 3])])
      if now - last < .05:
        continue
      last, data = now, structs.RadarData()
      tracker.publish(data, state.vEgo)
      guard.update(data, now, state.vEgo, state.steeringAngleDeg, now)
      for seen, warning in ((guard.left, state.leftBlindspot), (guard.right, state.rightBlindspot)):
        warned += warning
        missed += warning and seen is None
  return {'value': 100. * missed / warned if warned else None}


def turning(q, folder):
  """s of a signalled turn in which the model was not asked to turn."""
  from openpilot.selfdrive.controls.lib import desire_helper
  helper, seen, start, lost, count, settings = desire_helper.DesireHelper(), {}, None, 0, 0, {}

  def number(key):
    try:
      return float(settings.get(key, b'0'))
    except ValueError:
      return 0.
  helper.params = NS(get_int=lambda key: int(number(key)), get_float=number, get_bool=lambda key: number(key) == 1)
  for e in messages(folder / q['log']):
    which, now = e.which(), e.logMonoTime * 1e-9
    if which == 'initData':
      settings = {entry.key: bytes(entry.value) for entry in e.initData.params.entries}
    elif which in ('carState', 'carControl', 'carrotMan', 'radarState'):
      seen[which] = getattr(e, which)
      start = now if start is None else start
    elif which == 'modelV2' and len(seen) == 4:
      states = e.modelV2.meta.desireState
      helper.update(seen['carState'], e.modelV2, seen['carControl'].latActive, states[3] + states[4], seen['carrotMan'], seen['radarState'],
                    indicator_valid=True, assistant_valid=True)
      if q['from'] <= now - start <= q['to']:
        count += 1
        lost += str(helper.desire) not in ('1', '2', 'turnLeft', 'turnRight')
  return {'value': lost * .05 if count else None}


def alarms(q, folder):
  """Takeovers that are noted although nobody took over."""
  try:
    from openpilot.selfdrive.navigation.takeovers import Takeovers
  except ImportError:
    return {'value': None}
  found, state, control, changing, last = [], None, None, False, 0.
  recorder = Takeovers(found.append)
  for e in messages(folder / q['log']):
    which, now = e.which(), e.logMonoTime * 1e-9
    if which == 'carState':
      state = e.carState
    elif which == 'carControl':
      control = e.carControl
    elif which == 'modelV2':
      changing = str(e.modelV2.meta.laneChangeState) != 'off'
    if state is not None and now - last >= .1:
      last = now
      recorder.update(now, now, state, control, changing)
  return {'value': float(sum(row['what'] in ('brake', 'steer') for row in found))}


CHECKS = {'steering': steering, 'lines': lines, 'behind': behind, 'turning': turning, 'alarms': alarms}


def main():
  question, folder = json.loads(sys.argv[1]), Path(sys.argv[2])
  try:
    answer = CHECKS[question['check']](question, folder)
  except Exception as error:  # the other version may still answer
    answer = {'value': None, 'error': f'{type(error).__name__}: {error}'[:300]}
  print('ANSWER ' + json.dumps(answer))


if __name__ == '__main__':
  main()
