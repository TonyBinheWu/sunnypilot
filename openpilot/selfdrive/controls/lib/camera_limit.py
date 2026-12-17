"""Conservative, session-only cruise ceiling for FormosaPilot 1.0."""
import math

from openpilot.selfdrive.modeld.camera_speed_sign import LIMITS


class CameraLimit:
  def __init__(self):
    self.last_eof = 0
    self.clear()

  def clear(self):
    self.last = None
    self.count = 0
    self.limit = 0
    self.request = None

  def update(self, sm, request, active):
    cs = sm['carState']
    stamp = sm.logMonoTime['modelV2']
    if not sm['selfdriveState'].enabled:
      self.clear()
      self.last_eof = stamp
      return 0
    if not active:
      # A transient override or an uninitialized PCM speed is not a disengagement.
      self.last, self.count = None, 0
      self.last_eof = stamp
      return self.limit
    if self.request is not None and abs(request - self.request) > .1:
      # Reducing the driver's setting must never raise the effective target.
      if request <= self.limit:
        self.limit = 0
      self.request = request
      self.last, self.count = None, 0
      self.last_eof = stamp
      return self.limit
    self.request = request
    if (cs.brakePressed or cs.gasPressed or cs.standstill or str(cs.gearShifter) != 'drive'
        or cs.leftBlinker or cs.rightBlinker or cs.vEgo < 4. or not abs(cs.steeringAngleDeg) < 10.):
      self.last, self.count = None, 0
      self.last_eof = stamp
      return self.limit
    if 'cameraSpeedSign' not in sm.logMonoTime or not sm.valid['cameraSpeedSign']:
      self.last, self.count = None, 0
      return self.limit
    sign = sm['cameraSpeedSign']
    eof, publication = sign.timestampEof, sm.logMonoTime['cameraSpeedSign']
    if eof == self.last_eof or 0 < publication - stamp <= 50_000_000:
      return self.limit
    if (eof < self.last_eof or not 0 < eof <= publication or not 0 <= stamp - publication <= 300_000_000
        or stamp - eof > 350_000_000 or sign.limitKph not in LIMITS or not 42 <= sign.diameter <= 190
        or not (0. < sign.x < 4096. and 0. < sign.y < 2048.)):
      self.last, self.count = None, 0
      return self.limit

    if (self.last is not None and sign.frameId > self.last.frameId and sign.limitKph == self.last.limitKph
        and 100_000_000 <= eof - self.last_eof <= 350_000_000
        and .95 <= sign.diameter / self.last.diameter <= 1.45
        and math.hypot(sign.x - self.last.x, sign.y - self.last.y) < sign.diameter):
      self.count += 1
    else:
      self.count, self.first_size = 1, sign.diameter
    self.last, self.last_eof = sign, eof
    if self.count >= 4 and sign.diameter >= 1.15 * self.first_size and sign.limitKph < (self.limit or request):
      # Do not restore a higher target on a missed frame, timeout or a new sign.
      # Only an explicit cruise adjustment or disengagement releases a confirmed cap.
      self.limit = sign.limitKph
    return self.limit
