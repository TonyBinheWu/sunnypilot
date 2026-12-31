"""The last metres before a stop on Hyundai CAN-FD: the brakes ease off with the plan, and only while that surely stops the car."""
import pytest

from openpilot.cereal import car, log
from openpilot.selfdrive.controls.lib.longcontrol import LongControl, LongCtrlState
from openpilot.selfdrive.controls.tests.test_longcontrol_hyundai_tuning import make_cp
from opendbc.car.hyundai.values import HyundaiFlags

# speed, acceleration, plan and distance every 0.1 s, EV6 route 219 segment 60. The command went to -2.01 there
STOP = [(1.92, -2.14, -1.77, 5.19), (1.72, -2.02, -1.65, 4.98), (1.53, -1.90, -1.53, 4.70), (1.36, -1.77, -1.41, 4.54), (1.17, -1.63, -1.25, 4.38),
        (1.03, -1.56, -1.15, 4.22), (.89, -1.52, -1.10, 4.11), (.69, -1.56, -.96, 3.95), (.56, -1.53, -.87, 3.90)]


def stop(flags=HyundaiFlags.CANFD, change=None, brand="hyundai"):
  cp = make_cp(brand)
  cp.stopAccel, cp.flags = -2., int(flags)
  control = LongControl(cp)
  control.long_control_state, control.last_output_accel = LongCtrlState.pid, -1.86
  out = []
  for v, a, target, distance in STOP:
    cs = car.CarState.new_message(canValid=True, gearShifter="drive", vEgo=v, aEgo=a)
    plan = log.LongitudinalPlan.new_message(modelMonoTime=1_000_000_000, aTarget=target, shouldStop=True)
    radar = log.RadarState.new_message()
    radar.leadOne.status, radar.leadOne.dRel = True, distance
    if change:
      change(cs, plan, radar)
    out += [float(control.update(True, cs, plan, (-3.5, 2.), 0., radar)[0]) for _ in range(10)]
  return out


def test_brakes_ease_off_with_the_plan():
  out = stop()
  assert out[-1] == pytest.approx(-.87, abs=.02) and min(out) >= -1.86
  assert max(b - a for a, b in zip(out, out[1:], strict=False)) <= .02 + 1e-6


@pytest.mark.parametrize("change", [
  lambda cs, plan, radar: setattr(radar.leadOne, "dRel", 1.5),
  lambda cs, plan, radar: setattr(radar.leadCutInRisk, "status", True),
  lambda cs, plan, radar: setattr(plan, "fcw", True),
  lambda cs, plan, radar: setattr(cs, "stockAeb", True),
  lambda cs, plan, radar: setattr(cs, "canTimeout", True),
  lambda cs, plan, radar: setattr(cs, "aEgo", -.1),     # the car does not follow
  lambda cs, plan, radar: setattr(plan, "aTarget", -.1),  # the plan would not stop it
])
def test_otherwise_the_brakes_build_up_as_before(change):
  assert stop(change=change)[-1] == pytest.approx(-2., abs=.02)


@pytest.mark.parametrize("flags, brand", [(0, "hyundai"), (HyundaiFlags.CANFD, "toyota")])
def test_other_cars_are_unchanged(flags, brand):
  assert stop(flags, brand=brand)[-1] == pytest.approx(-2., abs=.02)
