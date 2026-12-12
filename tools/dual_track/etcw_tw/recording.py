"""Causal extraction from one local ETCW recording. Never read video, position, or account data."""
from dataclasses import dataclass
from math import isfinite, nan
from typing import NamedTuple

from . import MODEL

LOOKAHEAD = 16.0


class Track(NamedTuple):
  key: int
  distance: float
  lateral: float  # signed distance from radar's path, not object class
  speed: float    # relative to ego
  lateral_rate: float


@dataclass(frozen=True, slots=True)
class Frame:
  frame: int
  eof: int
  speed: float
  blocked: bool
  yaw_rate: float
  path: float
  left: float
  right: float
  confidence: float
  uncertainty: float
  radar_time: int
  lead: int
  tracks: tuple[Track, ...]
  execution_ms: float
  age_ms: float
  decoded_raw: bool = False


def at_distance(line):
  x, y = line.x, line.y
  if len(x) != 33 or len(y) != 33:
    return nan
  prev, value = x[0], y[0]
  if not (-1 <= prev <= 1 and isfinite(value)):
    return nan
  for i in range(1, 33):
    u = x[i]
    if not (prev < u < 500):
      return nan
    if u >= LOOKAHEAD:
      return y[i-1] + (y[i]-y[i-1]) * ((LOOKAHEAD-prev)/(u-prev))
    prev = u
  return nan


def radar_tracks(radar, now):
  stamp = radar.liveTracksMonoTime
  if not (0 < stamp <= now and now-stamp < 150_000_000) or any(radar.radarErrors.to_dict().values()):
    return 0, -1, ()
  tracks = {}
  lead = -1
  for group in ((radar.leadOne,), radar.leadsCenter, radar.leadsLeft, radar.leadsRight):
    if len(group) > 128:
      return 0, -1, ()
    for row in group:
      if not (row.status and row.radar and row.radarTrackId >= 0):
        continue
      key = row.radarTrackId
      if key in tracks:
        continue
      track = Track(key, row.dRel, row.dPath, row.vRel, row.vLat)
      if 0 < track.distance <= 90 and abs(track.speed) <= 70 and abs(track.lateral) <= 8 and abs(track.lateral_rate) <= 15:
        tracks[key] = track
        if key == radar.leadOne.radarTrackId and radar.leadOne.status and radar.leadOne.radar:
          lead = key
  return stamp, lead, tuple(tracks.values())


def _remember(records, stamp, sample):
  records.append((stamp, sample))
  # Logger multiplexing can deliver several newer, 100 Hz car samples before a 20 Hz model frame.
  del records[:-16]


def _latest(records, now, ttl):
  return next((sample for t, sample in reversed(records) if 0 < t <= now and now-t < ttl), None)


def frames(events):
  """Yield None at discontinuities. ETA comparisons never use future messages as input."""
  cars, poses, radars = [], [], []
  for e in events:
    now = e.logMonoTime
    kind = e.which()
    if kind == 'carState':
      c = e.carState
      ok = e.valid and c.canValid and not c.canTimeout and str(c.gearShifter) == 'drive' and 0 <= c.vEgo < 75
      blocked = c.steeringPressed or c.leftBlinker or c.rightBlinker or c.brakePressed or c.gasPressed
      _remember(cars, now, (c.vEgo, blocked) if ok else None)
    elif kind == 'livePose':
      p = e.livePose
      ok = e.valid and p.inputsOK and p.sensorsOK and p.angularVelocityDevice.valid and abs(p.angularVelocityDevice.z) < 2
      _remember(poses, now, p.angularVelocityDevice.z if ok else nan)
    elif kind == 'radarState':
      _remember(radars, now, radar_tracks(e.radarState, now) if e.valid else None)
    elif kind == 'modelV2':
      m = e.modelV2
      car = _latest(cars, now, 100_000_000)
      if (not e.valid or not car or str(m.actionModelSource) != 'usbGpu' or m.actionModelId != MODEL or
          m.alpamayoQueryMonoTime or m.frameId != m.frameIdExtra or not 0 < m.timestampEof <= now or
          now-m.timestampEof >= 150_000_000 or not 0 < m.modelExecutionTime < .15 or
          len(m.laneLines) != 4 or len(m.laneLineProbs) != 4 or len(m.laneLineStds) != 4):
        yield None
        continue
      raw = m.rawPredictions
      if raw:
        # Some research logs retain SEND_RAW_PRED. Validate the optimized path
        # against the original decoder, without exporting tensors or actions.
        import numpy as np
        from .decoder import decode, reference, SHAPE
        packet = np.frombuffer(raw, dtype='<f4').reshape(SHAPE)
        heads, stock = decode(packet), reference(packet)
        if heads.keys() != stock.keys() or any(not np.array_equal(v, stock[k]) for k, v in heads.items()):
          raise ValueError('recorded ETCW decoder mismatch')
      speed, blocked = car
      blocked |= str(m.meta.laneChangeState) != 'off'
      yaw = _latest(poses, now, 120_000_000)
      stamp, lead, tracks = _latest(radars, now, 120_000_000) or (0, -1, ())
      if not stamp or now-stamp >= 150_000_000:
        stamp, lead, tracks = 0, -1, ()
      probs = m.laneLineProbs[1], m.laneLineProbs[2]
      stds = m.laneLineStds[1], m.laneLineStds[2]
      yield Frame(m.frameId, m.timestampEof, speed, blocked, nan if yaw is None else yaw, at_distance(m.position),
                  at_distance(m.laneLines[1]), at_distance(m.laneLines[2]),
                  min(probs) if all(0 <= p <= 1 for p in probs) else 0.,
                  max(stds) if all(0 <= s < 100 for s in stds) else nan,
                  stamp, lead, tracks, m.modelExecutionTime*1000, (now-m.timestampEof)*1e-6, bool(raw))
