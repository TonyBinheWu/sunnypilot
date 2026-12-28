"""The collision warning that looks at what the car really does."""
import math
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.controls.lib.late_braking_warning import NEEDED, REPEAT, LateBrakingWarning, required_deceleration

# Every 0.1 s: speed km/h, acceleration, distance, speed and acceleration of the truck. EV6 route 1f1 segment 27, the driver braked at 1654.27.
TRUCK_STOPS = [(42.0, -.19, 21.0, 37, -2.6), (42.0, -.18, 20.8, 36, -3.1), (41.8, -.3, 20.7, 34, -3.7), (41.8, -.23, 20.5, 33, -4.0),
               (41.6, -.4, 20.0, 30, -4.0), (41.4, -.48, 19.8, 30, -4.1), (41.1, -.59, 19.6, 28, -4.3), (40.9, -.67, 19.1, 27, -4.3),
               (40.6, -.75, 18.6, 24, -4.3), (40.3, -.8, 18.1, 23, -4.3), (39.9, -.95, 17.8, 22, -4.3), (39.5, -1.13, 17.3, 20, -4.4),
               (38.9, -1.32, 16.6, 18, -4.5), (38.4, -1.32, 15.8, 16, -4.6), (37.8, -1.48, 15.1, 14, -4.6)]


def drive(rows, warning=None, step=.1, start=1651.79, seen=lambda d: d):
  warning = warning or LateBrakingWarning()
  return [round(start + i * step, 2) for i, (v, a, d, vl, al) in enumerate(rows)
          if warning.update(start + i * step, v / 3.6, a, (d, vl / 3.6, al, seen(d)))]


def test_warns_more_than_a_second_before_the_driver_had_to_brake():
  at, = drive(TRUCK_STOPS)
  assert 1652.5 <= at <= 1653.1


def test_silent_once_the_car_brakes_as_requested():
  strong = [(v, min(a, -3.) if i >= 6 else a, d, vl, al) for i, (v, a, d, vl, al) in enumerate(TRUCK_STOPS)]
  assert not drive(strong[:12])


def test_needs_a_vehicle_that_the_camera_sees_there():
  assert not drive(TRUCK_STOPS, seen=lambda d: 1.35 * d + 3)  # a radar echo in front of the real vehicle
  jump = [(20., -.9, 16.3, 14., -.9), (20., -.9, 8.1, 1., 0.), (19., -.9, 7.6, 0., 0.)]
  assert not drive(jump)


@pytest.mark.parametrize('v,a,d,vl,al', [
  (50, 0., 28., 50, 0.),       # following
  (50, -1.2, 24., 40, -1.2),   # both slow down
  (60, -1.5, 70., 0, 0.),      # up to a queue
  (30, -2.9, 14., 0, 0.),      # the last metres of a stop
  (100, 0., 35., 95, 0.), (110, -.5, 60., 80, 0.), (12, -.5, 4., 0, 0.)])
def test_ordinary_traffic_is_silent(v, a, d, vl, al):
  rows = []
  for _ in range(12):
    rows.append((v, a, d, vl, al))
    d += (vl - v) / 3.6 * .1
    v, vl = max(0., v + a * .36), max(0., vl + al * .36)
  assert not drive(rows)


def test_warns_when_the_brakes_stay_too_weak_for_a_standing_queue():
  rows = [(30. - .65 * i, -1.8, 14. - (30. - .32 * i) / 36 * i, 0., 0.) for i in range(12)]
  assert len(drive(rows)) == 1


def test_required_deceleration():
  assert required_deceleration(20., 0., 200., 20., 0.) == 0.
  assert required_deceleration(20., 0., 57., 0., 0.) == pytest.approx(400 / (2 * 40.))   # 16 m of reaction, 1 m left
  assert required_deceleration(20., 0., 10., 0., 0.) == math.inf
  assert required_deceleration(5., -4., 6., 0., 0.) < required_deceleration(5., -1., 6., 0., 0.)
  assert required_deceleration(20., 0., 30., 20., -6.) > NEEDED


def test_one_warning_at_a_time_and_only_with_valid_input():
  warning = LateBrakingWarning()
  close = [(50., 0., 20. - 1.3 * i, 3.2, 0.) for i in range(12)]
  assert len(drive(close, warning)) == 1
  assert not drive(close[:4], warning, start=1651.79 + REPEAT / 2)
  assert not LateBrakingWarning().update(1., math.nan, 0., (5., 0., 0., 5.))
  assert not LateBrakingWarning().update(1., 20., 0., None)


def test_live_input():
  class SM(dict):
    valid, logMonoTime = {'radarState': True, 'modelV2': True}, {}

  def run(prob=1., enabled=True, **car):
    warning, warned = LateBrakingWarning(), False
    for i, (v, a, d, vl, al) in enumerate(TRUCK_STOPS):
      now = 10. + i * .1
      sm = SM(radarState=NS(leadOne=NS(status=True, dRel=d, vLead=vl / 3.6, aLeadK=al)), modelV2=NS(leadsV3=[NS(prob=prob, x=[d + 1.52])]))
      sm.logMonoTime = {'radarState': int(now * 1e9), 'modelV2': int(now * 1e9)}
      cs = NS(**{'vEgo': v / 3.6, 'aEgo': a, 'canValid': True, 'brakePressed': False, 'gasPressed': False, **car})
      for _ in range(3):  # the same radar message counts once
        warned |= warning.update_live(now + .01, cs, sm, enabled)
    return warned

  assert run()
  assert not run(prob=.2) and not run(enabled=False) and not run(brakePressed=True) and not run(gasPressed=True) and not run(canValid=False)
