"""Compare longitudinal reference profiles offline. No CAN, messaging, device or model API."""
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Sample:
  time_s: float
  speed_mps: float
  acceleration: float
  jerk: float


def profile(start_mps, end_mps, seconds, *, hz=100):
  """Quintic speed interpolation with zero endpoint acceleration and jerk."""
  if (not all(type(x) in (int, float) and math.isfinite(x) and 0 <= x <= 100 for x in (start_mps, end_mps, seconds))
      or seconds < .1 or type(hz) is not int or not 10 <= hz <= 200):
    raise ValueError('invalid replay interval')
  dv = end_mps - start_mps
  steps = math.ceil(seconds * hz)
  for i in range(steps + 1):
    u = i / steps
    speed = start_mps + dv * u**3 * (10 + u * (-15 + 6*u))
    a = dv * 30 * u**2 * (1-u)**2 / seconds
    j = dv * 60 * u * (1-u) * (1-2*u) / seconds**2
    yield Sample(u * seconds, speed, a, j)


def compare(start, end, seconds, distance_m):
  if type(distance_m) not in (int, float) or not math.isfinite(distance_m) or distance_m < 0:
    raise ValueError('invalid measured distance')
  samples = list(profile(start, end, seconds))
  distance = seconds * (start + end) / 2
  return {'distance_m': distance, 'exceeds_distance': distance > distance_m,
          'peak_abs_accel_mps2': max(abs(s.acceleration) for s in samples),
          'peak_abs_jerk_mps3': max(abs(s.jerk) for s in samples)}


if __name__ == '__main__':
  import json
  cases = {'start': (0, 5, 6, 30), 'stop': (5, 0, 6, 18), 'short_cut_in': (10, 3, 3, 8)}
  print(json.dumps({key: compare(*args) for key, args in cases.items()}, indent=2))
