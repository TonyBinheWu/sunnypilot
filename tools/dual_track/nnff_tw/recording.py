"""One segment at a time. Retain only control and motion data required for local scoring."""
from collections import Counter
from dataclasses import dataclass, field
from math import isfinite, nan

import numpy as np

from ..etcw_tw.recording import frames

MAX_ROWS = 24_000


def diagnostic(state):
  """Never infer activation from a switch, nonzero PID term or an old unversioned array."""
  mode = str(state.nnffMode)
  if mode == 'unknown':
    return mode
  if mode == 'full':
    if (state.active and state.nnffCalls in (3, 4) and state.nnffStageNs > 0 and isfinite(state.nnffFeedforward)
        and len(state.nnLog) in (0, 18) and all(map(isfinite, state.nnLog))):
      return mode
  elif mode in ('inactive', 'missingModel', 'conventional', 'lite') and state.active == (mode != 'inactive'):
    if not (state.nnffCalls or state.nnffStageNs or len(state.nnLog) or state.nnffFeedforward or state.nnffFrameId):
      return mode
  return 'invalid'


@dataclass
class Capture:
  counts: Counter = field(default_factory=Counter)
  cars: list = field(default_factory=list)
  rolls: list = field(default_factory=list)
  vertical: list = field(default_factory=list)
  control: list = field(default_factory=list)
  plans: list = field(default_factory=list)
  samples: dict = field(default_factory=dict)
  timing: list = field(default_factory=list)
  gain: float = nan
  delay: float | None = None
  rows: list = field(default_factory=list)

  def extract(self, stream):
    self.rows = list(frames(self._observe(stream)))
    return self

  def _observe(self, stream):
    for event in stream:
      kind = event.which()
      t = event.logMonoTime
      if kind == 'initData':
        config = {p.key: p.value for p in event.initData.params.entries
                  if p.key in ('NNFF', 'LateralTorqueCustom', 'LateralTorqueKf')}
        if config.get('NNFF') == b'1':
          self.counts['configured_on'] += 1
        gain = config.get('LateralTorqueKf', b'')
        if config.get('LateralTorqueCustom') == b'1' and 0 < len(gain) <= 4 and gain.isdigit():
          self.gain = int(gain)*.01
      elif kind == 'carParams' and event.valid:
        cp = event.carParams
        if (cp.carFingerprint != 'KIA_EV6' or str(cp.steerControlType) != 'torque' or cp.lateralTuning.which() != 'torque'
            or not cp.lateralTuning.torque.useSteeringAngle or not 0 <= cp.steerActuatorDelay <= 1):
          raise ValueError('this replay profile requires KIA_EV6 torque with steering angle feedback')
        if self.delay is not None and self.delay != cp.steerActuatorDelay:
          raise ValueError('mixed configurations')
        self.delay = cp.steerActuatorDelay
      elif kind == 'controlsState':
        source = event.controlsState.lateralPlanMonoTime
        lat = event.controlsState.lateralControlState
        if not event.valid or lat.which() != 'torqueState':
          self.control.append((t, source, 0, nan, nan, nan, nan, -1))
          if len(self.control) > MAX_ROWS:
            raise ValueError('split the log into single segments')
          continue
        s = lat.torqueState
        mode = diagnostic(s)
        self.counts[mode] += 1
        if s.active:
          self.counts['active'] += 1
          self.counts['active_'+mode] += 1
        if mode == 'full':
          self.timing.append(s.nnffStageNs/1e6)
          self.counts['inferences'] += s.nnffCalls
          self.counts['stage_ge_10ms'] += int(s.nnffStageNs >= 10_000_000)
          if len(s.nnLog) == 18:
            self.samples[len(self.control)] = (tuple(s.nnLog), s.nnffFeedforward)
        self.control.append((t, source, s.active and mode != 'invalid', s.desiredLateralAccel, s.actualLateralAccel, s.output, s.f,
                             s.nnffFrameId if mode == 'full' else -1))
      elif kind == 'carState':
        c = event.carState
        ok = (event.valid and c.canValid and not c.canTimeout and str(c.gearShifter) == 'drive'
              and not (c.steeringPressed or c.leftBlinker or c.rightBlinker or c.brakePressed or c.gasPressed)
              and 0 < c.vEgo < 75 and abs(c.steeringAngleDeg) < 720 and abs(c.aEgo) < 20)
        self.cars.append((t, ok, c.vEgo, c.steeringAngleDeg, c.aEgo, c.steeringTorqueEps))
        yield event
      elif kind == 'liveParameters':
        p = event.liveParameters
        self.rolls.append((t, p.roll if event.valid and p.valid and abs(p.roll) < .35 else nan))
      elif kind == 'accelerometer':
        a = event.accelerometer
        if a.which() == 'acceleration' and len(a.acceleration.v) == 3:
          # Same device vertical convention as locationd. Use measured sensor time, never reception time.
          z = -a.acceleration.v[0]
          ok = event.valid and 0 <= t-a.timestamp < 80_000_000 and abs(z) < 40
          self.vertical.append((a.timestamp, z if ok else nan))
      elif kind == 'livePose':
        yield event
      elif kind == 'modelV2':
        m = event.modelV2
        cols = (m.acceleration.y, m.orientation.x, m.orientation.y)
        plan = [list(col) for col in cols] if all(len(col) == 33 for col in cols) else None
        self.plans.append((t, plan))
        yield event
      # Radar is not consumed by Preview._lateral.
      if max(len(self.plans)*4, len(self.control), len(self.cars), len(self.vertical), len(self.rolls)) > MAX_ROWS:
        raise ValueError('split the log into single segments')


def align(times, records, ttl):
  """Preceding measurement within TTL. Unknown after invalid, duplicate or reordered messages."""
  if not records:
    return np.full((len(times), 1), nan)
  data = np.array(records, dtype=float)
  ts = data[:, 0]
  if np.any(np.diff(ts) <= 0):
    raise ValueError('out-of-order telemetry')
  idx = np.searchsorted(ts, times, side='right') - 1
  out = data[idx, 1:]
  out[(idx < 0) | (times-ts[idx] >= ttl)] = nan
  return out
