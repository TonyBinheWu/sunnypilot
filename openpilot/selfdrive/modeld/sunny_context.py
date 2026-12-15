"""Supply fresh, unadjusted speed limits to models that declare the input."""
from openpilot.sunnypilot.modeld_v2.foveation import road_context


def _fresh(sm, key, now_ns, ttl_ns):
  return (key in sm.valid and sm.valid[key] and sm.alive[key] and
          0 < sm.logMonoTime[key] <= now_ns <= sm.logMonoTime[key] + ttl_ns)


def speed_input(sm, now_ns, width, *, vision_only):
  # Both navigation providers publish m/s. A posted limit is independent of
  # cruise set speed, camera enforcement offsets and planning targets.
  limit = 0.
  for key in ('navInstructionCarrot', 'navInstruction'):
    if _fresh(sm, key, now_ns, 1_500_000_000):
      msg = sm[key]
      stamp = getattr(msg, 'carrotSourceMonoTime', 0)
      if stamp and not 0 <= now_ns - stamp <= 1_500_000_000:
        continue
      if 0 < msg.speedLimit < 45.:
        limit = msg.speedLimit
        break
  points = ()
  if width == 162 and not vision_only and _fresh(sm, 'liveTracks', now_ns, 150_000_000):
    radar = sm['liveTracks']
    if not any(radar.errors.to_dict().values()):
      points = ((p.dRel, p.yRel, p.vRel, p.aRel) for p in radar.points)
  return road_context(limit, points, width)
