"""Causal observations and retrospective labels for local driver-preference replay."""

from dataclasses import dataclass
from hashlib import sha256
import math
import re
from statistics import median


def vehicle_key(cp):
  vin = cp.carVin.upper()
  if re.fullmatch(r'[A-HJ-NPR-Z0-9]{17}', vin) and vin != '0' * 17:
    return cp.carFingerprint + '@' + sha256(vin.encode('ascii')).hexdigest()[:24]
  return cp.carFingerprint


@dataclass(frozen=True, slots=True)
class Row:
  t: float
  v: float
  a: float
  model_a: float
  distance: float | None
  relative_v: float
  track: int
  model_id: str
  standstill: bool

  def gap(self):
    if self.distance is not None and self.v >= 5 and abs(self.relative_v) < 1 and abs(self.a) < 0.5:
      h = self.distance / self.v
      if 0.6 <= h <= 5:
        return h
    return None

  def motion_features(self):
    # Only signals known at prediction time. The recorded action is the baseline.
    return [
      1.0,
      self.v / 30.0,
      float(self.distance is not None),
      min(self.distance or 0.0, 100.0) / 100.0,
      max(-1.0, min(1.0, self.relative_v / 10.0)),
      self.model_a / 3.0,
    ]


def observations(messages):
  """Yield rows at 5 Hz, with None delimiting interruptions even in an unbounded live stream."""
  latest = {}
  model_id = None
  last_sample = -math.inf
  excluded_until = -math.inf
  previous_lead = None
  last_had_lead = None
  last_driver_input = -math.inf
  for key, t, value in messages:
    if key not in ('carState', 'carControl', 'radarState', 'modelV2'):
      continue
    latest[key] = (t, value)
    if key != 'carState':
      continue
    fresh = all(
      k in latest and 0 <= t - latest[k][0] < age and latest[k][1] is not None
      for k, age in [('carControl', 0.25), ('radarState', 0.35), ('modelV2', 0.35), ('carState', 0.1)]
    )
    clean = False
    if fresh:
      cs, cc, radar, model = (latest[k][1] for k in ('carState', 'carControl', 'radarState', 'modelV2'))
      v, a, model_a = cs.vEgo, cs.aEgo, model.action.desiredAcceleration
      source = str(model.actionModelSource)
      # Keep USB keys compatible with profiles already saved on the device.
      identity = model.actionModelId if source == 'usbGpu' else f'{source}/{model.actionModelId}'
      lead = radar.leadOne
      distance, relative_v, track = (lead.dRel, lead.vRel, lead.radarTrackId) if lead.status else (None, 0.0, -1)
      clean = (
        cs.canValid and not cs.canTimeout
        and not (radar.radarErrors.canError or radar.radarErrors.radarFault or radar.radarErrors.wrongConfig or radar.radarErrors.radarUnavailableTemporary)
        and str(cs.gearShifter) == 'drive'
        and not cc.longActive and not cc.latActive
        and not cs.cruiseState.enabled
        and not (cs.doorOpen or cs.seatbeltUnlatched or cs.parkingBrake or cs.espActive)
        and not (cs.stockAeb or cs.stockFcw or cs.gasPressed and cs.brakePressed)
        and source in ('internal', 'usbGpu', 'jetlink')
        and bool(model.actionModelId)
        and math.isfinite(v)
        and v >= 0
        and math.isfinite(a)
        and -2.8 < a < 2.5
        and math.isfinite(model_a)
        and math.isfinite(relative_v)
        and (distance is None or math.isfinite(distance) and distance > 0)
      )
      if not clean:
        last_driver_input = -math.inf
      elif cs.gasPressed or cs.brakePressed:
        last_driver_input = t
      # Include one-pedal coasting through a normal stop, but require recent
      # evidence of a driver operating a pedal in this manual interval.
      clean = clean and 0 <= t - last_driver_input <= 15.
      if previous_lead and distance is not None:
        prev_t, prev_d, prev_v, prev_track = previous_lead
        if t - prev_t <= 0.35 and (track != prev_track or abs(distance - prev_d - prev_v * (t - prev_t)) > 2.5):
          clean = False
      previous_lead = (t, distance, relative_v, track) if distance is not None else None
      if last_had_lead is not None and last_had_lead != lead.status:
        clean = False
      last_had_lead = lead.status
    else:
      previous_lead = None
      last_had_lead = None
      last_driver_input = -math.inf
    if not clean or (model_id is not None and (t - last_sample > 0.45 or identity != model_id)):
      if model_id is not None:
        yield None
      model_id = None
      excluded_until = t + 1.0
    if clean and t >= excluded_until and t - last_sample >= 0.195:
      last_sample = t
      model_id = identity
      yield Row(t, v, a, model_a, distance, relative_v, track, model_id, cs.standstill)


def event_messages(events):
  for event in events:
    key = event.which()
    if key in ('carState', 'carControl', 'radarState', 'modelV2'):
      yield key, event.logMonoTime * 1e-9, getattr(event, key) if event.valid else None


def manual_runs(events):
  run = []
  for row in observations(event_messages(events)):
    if row is None:
      if len(run) > 10:
        yield run[:-5]
      run = []
    else:
      run.append(row)
  if len(run) >= 6:
    yield run


def brake_onset(values):
  # Require a sustained deceleration and an observable start within this window.
  for i in range(1, len(values) - 2):
    if values[i - 1] > -0.4 and all(v <= -0.4 for v in values[i : i + 3]):
      return i
  return None


def stops(run):
  """Normal approach ending in three stopped samples, including up to 15 s of context."""
  last_stop = -1
  for i in range(2, len(run)):
    if any(not s.standstill or s.v > 0.4 for s in run[i - 2 : i + 1]):
      continue
    if i - last_stop >= 10:
      start = max(last_stop + 1, i - 75, 0)
      approach = run[start : i + 1]
      onset = brake_onset([r.a for r in approach])
      if len(approach) > 8 and onset is not None and approach[onset].v > 2.0 and approach[0].a > -0.4 and max(r.v for r in approach[: onset + 1]) >= 3.0:
        yield approach, onset
    last_stop = i


def steady_gaps(run):
  # One median per continuous two-second window, not 100 correlated CAN samples/s.
  for i in range(0, len(run) - 9, 10):
    window = run[i : i + 10]
    gaps = [r.gap() for r in window]
    if all(g is not None for g in gaps) and len({r.track for r in window}) == 1:
      yield median(r.v for r in window), median(gaps)
