"""Incremental, device-local driver preference fitting. The live worker subscribes only."""
from collections import deque
import ctypes
from datetime import UTC, datetime
import json
import math
import os
from pathlib import Path
import signal
import sys
import time

from .samples import brake_onset, observations, steady_gaps, stops, vehicle_key


class OnlineLearner:
  def __init__(self, profiles, car):
    self.profiles = profiles
    self.car = car
    self.pending = deque()
    self.approach = deque(maxlen=76)
    self.window = []

  def observe(self, row):
    if row is None:
      self.pending.clear()
      self.approach.clear()
      self.window.clear()
      return None
    # Retain one second to discard the lead-in to an intervention or a changing target.
    self.pending.append(row)
    if len(self.pending) <= 5:
      return None
    row = self.pending.popleft()
    self.window.append(row)
    self.approach.append(row)
    gap = None
    if len(self.window) == 10:
      gap = next(steady_gaps(self.window), None)
      self.window.clear()

    stop = None
    if row.standstill and row.v <= 0.4 and len(self.approach) >= 9:
      recent = self.approach
      if all(recent[i].standstill and recent[i].v <= .4 for i in (-2, -3)) and not (recent[-4].standstill and recent[-4].v <= .4):
        stop = next(((seq, ix) for seq, ix in stops(list(recent)) if seq[-1] is row), None)
    if gap is None and stop is None:
      return None

    from .replay import before_stop, estimate, fit, gap_features
    profile = self.profiles.setdefault(self.car, {}).setdefault(row.model_id, {'gaps': 0, 'stops': 0})
    if gap is not None:
      v, headway = gap
      x = gap_features(v)
      if profile['gaps'] >= 30:
        predicted = estimate(profile['gapWeights'], x)
        profile['lastGap'] = {'actual': headway, 'predicted': predicted}
        profile['scoredGaps'] = profile.get('scoredGaps', 0) + 1
        profile['gapAbsError'] = profile.get('gapAbsError', 0.) + abs(predicted - headway)
      profile['gapWeights'] = fit([x], [headway], 'CPU', weights=profile.get('gapWeights'), steps=1)
      profile['gaps'] += 1
    if stop is not None:
      seq, ix = stop
      # Score before updating, so even the current stop cannot leak into its prediction.
      if profile['stops'] >= 3:
        w = profile['brakeWeights']
        assisted = brake_onset([r.model_a + estimate(w, r.motion_features()) for r in seq])
        profile['lastStop'] = {'actual': before_stop(seq, ix), 'large': before_stop(seq, brake_onset([r.model_a for r in seq])),
                               'assisted': before_stop(seq, assisted)}
        result = profile['lastStop']
        profile['scoredStops'] = profile.get('scoredStops', 0) + 1
        if result['large'] is not None and result['assisted'] is not None:
          profile['pairedStops'] = profile.get('pairedStops', 0) + 1
          for key in ('large', 'assisted'):
            error_key = key + 'AbsError'
            profile[error_key] = profile.get(error_key, 0.) + abs(result[key] - result['actual'])
      # Fixed batch shape avoids a new compilation for each approach duration.
      rows = [seq[i * (len(seq)-1) // 15] for i in range(16)]
      profile['brakeWeights'] = fit([r.motion_features() for r in rows], [r.a-r.model_a for r in rows], 'CPU',
                                    weights=profile.get('brakeWeights'), steps=1)
      profile['stops'] += 1
    return row.model_id


def spare_capacity(sm, now):
  for key, age in (('deviceState', 2.), ('modelV2', .25)):
    if not sm.valid[key] or not 0 <= now - sm.logMonoTime[key] * 1e-9 <= age:
      return False
  device, model = sm['deviceState'], sm['modelV2']
  return (device.started and str(device.thermalStatus) == 'green' and 0 < device.memoryUsagePercent < 80
          and len(device.cpuUsagePercent) > 0 and sum(device.cpuUsagePercent) / len(device.cpuUsagePercent) < 75
          and math.isfinite(model.frameDropPerc) and 0 <= model.frameDropPerc < 0.5
          and 0 < model.modelExecutionTime < 0.05)


def live_messages(sm, running):
  sources = ('carControl', 'radarState', 'modelV2', 'carState')
  healthy_since = None
  while running():
    sm.update(150)
    now = time.monotonic()
    if not spare_capacity(sm, now):
      healthy_since = None
    else:
      healthy_since = now if healthy_since is None else healthy_since
    if healthy_since is None or now - healthy_since < 2:
      yield 'carState', now, None
      continue
    for key in sorted((s for s in sources if sm.updated[s]), key=sm.logMonoTime.get):
      age = now - sm.logMonoTime[key] * 1e-9
      value = sm[key] if sm.valid[key] and 0 <= age < .35 else None
      yield key, sm.logMonoTime[key] * 1e-9, value


def main():
  # Never inherit a USB backend or a CPU thread pool from the driving environment.
  parent, path = int(sys.argv[1]), Path(sys.argv[2])
  if ctypes.CDLL(None).prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() != parent:
    return
  os.nice(19)
  os.sched_setscheduler(0, os.SCHED_IDLE, os.sched_param(0))
  from openpilot.cereal import car, messaging
  from openpilot.common.big_model_catalog import atomic_json
  from openpilot.common.params import Params

  params = Params()
  running = True
  def finish(*_):
    nonlocal running
    running = False
  signal.signal(signal.SIGTERM, finish)
  data = json.loads(path.read_text()) if path.is_file() else {'profiles': {}}
  while running and params.get_bool('IsOnroad') and not params.get_bool('IsOffroad'):
    blob = params.get('CarParams')
    if blob:
      with car.CarParams.from_bytes(blob) as cp:
        car_id = vehicle_key(cp) if cp.carFingerprint and not cp.notCar else ''
      if car_id:
        break
    time.sleep(.5)
  else:
    return

  learner = OnlineLearner(data['profiles'], car_id)
  sm = messaging.SubMaster(['carControl', 'carState', 'modelV2', 'radarState', 'deviceState'], poll='modelV2')
  dirty = False
  saved = 0
  for row in observations(live_messages(sm, lambda: running)):
    model = learner.observe(row)
    if model is not None:
      data.update(car=car_id, model=model, updated=int(datetime.now(UTC).timestamp()))
      dirty = True
    if dirty and time.monotonic() - saved >= 10:
      atomic_json(path, data)
      saved, dirty = time.monotonic(), False
  if dirty:
    atomic_json(path, data)


if __name__ == '__main__':
  main()
