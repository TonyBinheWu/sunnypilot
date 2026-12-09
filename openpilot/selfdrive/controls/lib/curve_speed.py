import math

from openpilot.common.constants import ACCELERATION_DUE_TO_GRAVITY

MAX_LAT_ACCEL = 2.8
MAX_ACCEL_OFFSET = 0.5
MAX_OFFSET_JERK = 0.5
LOOKAHEAD_TIME = 6.0
COMFORT_LAT_ACCEL = 2.0  # m/s², the near-curve budget used by the HKG planner
COMFORT_LOOKAHEAD = 4.0


class CurveSpeed:
  def __init__(self, dt):
    self.dt = dt
    self.accel_offset = 0.0

  def reset(self):
    self.accel_offset = 0.0

  def update(self, model, roll, *, enabled=True):
    if not enabled or not math.isfinite(roll):
      self.reset()
      return 0.

    target = 0.0
    prev_t, prev_lat = -1., 0.
    for t, v, yaw_rate in zip(model.position.t, model.velocity.x, model.orientationRate.z, strict=False):
      if not (0. <= t < LOOKAHEAD_TIME and v >= 3. and math.isfinite(v) and math.isfinite(yaw_rate)):
        prev_t, prev_lat = -1., 0.
        continue
      turn_accel = v * yaw_rate
      lat_accel = turn_accel - ACCELERATION_DUE_TO_GRAVITY * roll
      if abs(lat_accel) >= MAX_LAT_ACCEL:
        target = -MAX_ACCEL_OFFSET
        break
      # Ramp in before the full upstream threshold only on a sustained near bend.
      # Road bank alone or one noisy yaw sample cannot qualify this earlier response.
      near_lat = math.copysign(min(abs(turn_accel), abs(lat_accel)), turn_accel) if turn_accel * lat_accel > 0. else 0.
      if 0. <= prev_t and .1 <= t - prev_t <= 1. and t < COMFORT_LOOKAHEAD and near_lat * prev_lat > 0.:
        sustained = min(abs(near_lat), abs(prev_lat))
        if sustained > COMFORT_LAT_ACCEL:
          target = min(target, -MAX_ACCEL_OFFSET * (sustained - COMFORT_LAT_ACCEL) / (MAX_LAT_ACCEL - COMFORT_LAT_ACCEL))
      prev_t, prev_lat = t, near_lat
    max_step = MAX_OFFSET_JERK * self.dt
    self.accel_offset = max(self.accel_offset - max_step, min(target, self.accel_offset + max_step))
    return self.accel_offset
