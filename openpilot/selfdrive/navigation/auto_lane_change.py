"""Asks for a lane change by itself when the vehicle ahead is slow and the lane beside is free: only with AutoLaneChange, off by default.

It only presses the indicator button, as somebody on the web page would (car/parked_indicator.py). The car lights the lamp, waits some seconds so
that the driver and the others see it, and only then does the ordinary lane change get to know about it, with all of its own checks: lines, blind spot,
vehicles from behind, and the driver who stops it with the wheel or the lever. Nothing here steers.

When to ask is the free place that is also suggested on the screen (ui/lane_suggestion.py), with more asked of it: a line that the car reads as dashed,
a driver who looks ahead, at least 60 km/h, and the rules for lines and for vehicles from behind switched on.
"""
import time

from openpilot.common.forced_offroad import fresh
from openpilot.selfdrive.car.parked_indicator import ROOT
from openpilot.selfdrive.carrot.bluetooth.model import atomic_json
from openpilot.selfdrive.ui.driving_intent import turn_near
from openpilot.selfdrive.ui.lane_suggestion import LaneSuggester, senses_rear

PARAM = 'AutoLaneChange'
NEEDS = (('LaneLineCheck', 3), ('LaneChangeRearGuard', 1))  # without these rules it never asks
SERVICES = ('carControl', 'modelV2', 'radarState', 'liveTracks', 'longitudinalPlan', 'selfdriveState', 'driverMonitoringState', 'navInstructionCarrot')
SLOWEST = 60 / 3.6
SURE = 1.           # s that the place has to be offered
PAUSE = 45.         # s from one to the next
DASHED = (10, 15)    # carState's lane line: white, dashed or double with the dashed one on our side


def wanted(params):
  return params.get_bool(PARAM) and all(params.get_int(name) == value for name, value in NEEDS)


def attentive(sm, now):
  """Somebody is watched who looks ahead. Without the driver camera nobody is."""
  if not fresh(sm, 'driverMonitoringState', 1., now):
    return False
  driver = sm['driverMonitoringState']
  return not driver.dm2Disabled and not driver.cameraUnavailable and not driver.lockout and str(driver.alertLevel) == 'none' and \
    driver.visionPolicyState.faceDetected and not driver.visionPolicyState.isDistracted


def dashed(line):
  """Read by the car's own camera, white and dashed. Whatever it is not sure of does not count."""
  return line in DASHED


class AutoLaneChange:
  def __init__(self, params, send=None, clock=time.monotonic):
    self.params, self.clock = params, clock
    self.send = send or (lambda row: atomic_json(ROOT / 'request.json', row))
    self.suggester, self.on, self.style, self.read_at, self.rear = LaneSuggester(), False, None, -1e9, None
    self.side, self.since, self.asked = None, 0., -1e9

  def _read(self, now):
    if now - self.read_at < 1.:
      return
    self.read_at = now
    self.on = wanted(self.params)
    self.style = self.params.get_int('LongitudinalPersonality') if self.params.get_bool('DrivingStyles') else None
    if self.on and self.rear is None and (raw := self.params.get('CarParams')):
      from openpilot.cereal import car
      with car.CarParams.from_bytes(raw) as cp:
        self.rear = senses_rear(cp) and cp.carFingerprint == 'KIA_EV6'  # the guard for vehicles from behind was checked there

  def update(self, sm, now):
    """Returns the side that was asked for, mostly None."""
    self._read(now)
    if not self.on or not self.rear:
      self.side = None
      self.suggester.reset()
      return None
    value = self.suggester.update(sm, now, rear_sensed=True, turn_near=turn_near(sm, now), style=self.style)
    side = value['side'] if value is not None and value['phase'] == 'offer' else None
    if side is None or not self._may(sm, now, side):
      self.side = None
      return None
    if side != self.side:
      self.side, self.since = side, now
    if now - self.since < SURE or now - self.asked < PAUSE:
      return None
    self.asked, self.side = now, None
    self.send({'stamp': self.clock(), 'side': side, 'auto': True})
    return side

  @staticmethod
  def _may(sm, now, side):
    car, control = sm['carState'], sm['carControl']
    return (car.vEgo >= SLOWEST and control.latActive and control.longActive and not car.steeringPressed and not car.brakePressed and not car.gasPressed and
            not (car.leftBlinker or car.rightBlinker) and dashed(int(getattr(car, side + 'LaneLine', -1))) and attentive(sm, now) and
            fresh(sm, 'selfdriveState', .5, now) and str(sm['selfdriveState'].alertSize) in ('none', 'small'))
