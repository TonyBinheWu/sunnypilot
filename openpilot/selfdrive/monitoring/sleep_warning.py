"""Warning-only adaptation of commaai/openpilot 5df3948e AlwaysOnSleepFilter.

Use distinct camera timestamps, not the number of calls to the DM dispatcher.
The existing Carrot attention, lockout and forced deceleration policies are independent.
"""
from collections import deque
import math

from openpilot.cereal import car, log


class SleepWarning:
  def __init__(self):
    self.window = deque(maxlen=110)
    self.count = 0
    self.next_warning = 0
    self.reset()

  def reset(self):
    self.window.clear()
    self.start = self.previous = self.context = None

  def update(self, stamp, context, data, eligible):
    if not eligible or stamp <= 0:
      self.reset()
      return False
    pose = tuple(data.faceOrientation)
    if (len(pose) != 3 or not all(map(math.isfinite, pose)) or
        not .5 < data.sleepProb <= 1 or not 0 <= data.phoneProb <= .1):
      self.reset()
      return False
    if self.context != context or self.previous is None or not 0 < stamp - self.previous < 250_000_000:
      self.reset()
      self.start, self.context = stamp, context
    self.previous = stamp
    self.window.append((stamp, pose))
    while self.window[0][0] < stamp - 5_000_000_000:
      self.window.popleft()
    if any(max(axis) - min(axis) > math.radians(15.) for axis in zip(*(p for _, p in self.window), strict=True)):
      self.reset()
      return False
    if stamp - self.start < 10_000_000_000 or stamp < self.next_warning or self.count >= 3:
      return False
    self.count += 1
    self.next_warning = stamp + 60_000_000_000
    return True

  def observe(self, sm, dm, state, now, enabled):
    if not enabled or not sm.updated['driverStateV2']:
      self.reset()
      return
    stamp = sm.logMonoTime['driverStateV2']
    cs = sm['carState']
    driver = sm['driverStateV2'].rightDriverData if dm.wheel_on_right else sm['driverStateV2'].leftDriverData
    context = (sm['selfdriveState'].enabled, dm.wheel_on_right)
    eligible = (0 <= now - stamp / 1e9 < .25 and
                cs.gearShifter in (car.CarState.GearShifter.drive, car.CarState.GearShifter.low) and
                math.isfinite(cs.vEgo) and cs.vEgo >= dm.settings._ALERT_MIN_SPEED and
                state.activePolicy == log.DriverMonitoringState.MonitoringPolicy.vision and
                dm.face_detected and dm.pose.low_std and state.alertLevel == log.DriverMonitoringState.AlertLevel.none)
    if self.update(stamp, context, driver, eligible):
      state.visionPolicyState.alwaysOnSleep.warning = True
