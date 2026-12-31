"""The collision warning that looks at what the car really does."""
import ast
import math
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.controls.lib.late_braking_warning import NEEDED, OFF_NEEDED, OFF_REPEAT, REPEAT, LateBrakingWarning, required_deceleration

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


# Every 0.05 s from 34.1 s on: the accelerator had ended the speed control of an EV9, the steering went on and the car rolled up to the lead.
# The driver braked at 41.6 with 4.8 m left.
ROLLS_UP = [(48.2, -0.28, 19.6, 45.0, -0.4), (48.1, -0.36, 19.5, 44.9, -0.4), (48.0, -0.45, 19.5, 44.8, -0.4), (47.9, -0.46, 19.5, 44.3, -1.2),
            (47.8, -0.47, 19.4, 44.2, -0.9), (47.7, -0.46, 19.3, 44.1, -0.7), (47.7, -0.47, 19.2, 44.1, -0.7), (47.5, -0.53, 19.2, 44.3, -0.1),
            (47.4, -0.57, 19.2, 44.2, 0.2), (47.3, -0.58, 19.1, 44.1, -0.2), (47.2, -0.64, 19.1, 43.9, -0.5), (47.1, -0.63, 19.0, 43.8, -0.6),
            (47.0, -0.58, 19.0, 43.7, -0.6), (46.9, -0.53, 18.9, 43.7, -0.5), (46.8, -0.54, 18.9, 43.6, -0.5), (46.7, -0.46, 18.9, 43.5, -0.5),
            (46.6, -0.5, 18.9, 43.4, -0.5), (46.5, -0.5, 18.8, 43.3, -0.5), (46.5, -0.49, 18.8, 43.6, 0.3), (46.4, -0.44, 18.8, 43.5, -0.1),
            (46.3, -0.55, 18.7, 43.4, -0.3), (46.1, -0.61, 18.7, 43.3, -0.5), (46.0, -0.59, 18.6, 43.2, -0.5), (45.9, -0.6, 18.6, 42.7, -1.1),
            (45.8, -0.62, 18.6, 42.6, -1.4), (45.7, -0.62, 18.5, 42.5, -1.0), (45.6, -0.57, 18.5, 42.4, -0.8), (45.5, -0.6, 18.4, 42.3, -0.7),
            (45.4, -0.64, 18.4, 42.1, -0.7), (45.2, -0.66, 18.3, 42.0, -0.7), (45.2, -0.56, 18.3, 41.9, -0.6), (45.1, -0.58, 18.2, 41.5, -1.1),
            (45.0, -0.55, 18.1, 41.4, -1.1), (44.9, -0.54, 18.1, 41.3, -0.9), (44.8, -0.51, 18.0, 41.2, -0.9), (44.7, -0.53, 18.0, 41.4, -0.1),
            (44.6, -0.58, 18.0, 41.3, 0.1), (44.4, -0.63, 17.9, 41.2, -0.3), (44.3, -0.6, 17.8, 41.1, -0.3), (44.2, -0.69, 17.8, 41.0, -0.5),
            (44.0, -0.74, 17.8, 40.8, -0.7), (43.9, -0.73, 17.7, 40.7, -0.7), (43.8, -0.66, 17.6, 40.6, -0.7), (43.7, -0.59, 17.6, 40.5, -0.6),
            (43.6, -0.61, 17.5, 40.0, -1.1), (43.5, -0.54, 17.4, 39.9, -1.1), (43.5, -0.49, 17.4, 39.9, -0.9), (43.4, -0.5, 17.3, 39.4, -1.2),
            (43.2, -0.65, 17.3, 39.2, -1.4), (43.1, -0.7, 17.2, 39.1, -1.1), (42.9, -0.69, 17.1, 38.6, -1.4), (42.8, -0.72, 17.1, 38.5, -1.6),
            (42.6, -0.79, 17.0, 38.3, -1.2), (42.5, -0.75, 17.0, 37.8, -1.5), (42.4, -0.67, 16.9, 37.8, -1.5), (42.3, -0.66, 16.9, 37.6, -1.1),
            (42.2, -0.7, 16.8, 37.5, -1.1), (42.0, -0.72, 16.7, 37.0, -1.4), (42.0, -0.66, 16.6, 36.9, -1.6), (41.8, -0.69, 16.5, 36.4, -1.4),
            (41.6, -0.79, 16.4, 36.2, -1.6), (41.5, -0.81, 16.4, 35.7, -1.8), (41.4, -0.72, 16.3, 35.6, -1.7), (41.2, -0.72, 16.2, 35.5, -1.7),
            (41.1, -0.73, 16.1, 35.4, -1.2), (40.9, -0.76, 16.0, 34.5, -2.1), (40.8, -0.76, 15.9, 34.4, -2.1), (40.7, -0.75, 15.8, 34.2, -1.3),
            (40.5, -0.81, 15.7, 34.0, -1.1), (40.3, -0.85, 15.6, 33.5, -1.5), (40.2, -0.79, 15.5, 33.0, -2.2), (40.1, -0.74, 15.5, 32.9, -1.9),
            (40.0, -0.73, 15.4, 32.8, -1.3), (39.8, -0.8, 15.3, 32.2, -1.6), (39.7, -0.78, 15.1, 32.1, -1.7), (39.6, -0.71, 15.1, 31.6, -1.7),
            (39.4, -0.76, 15.0, 31.5, -1.7), (39.3, -0.81, 14.9, 30.6, -2.5), (39.1, -0.84, 14.8, 30.5, -2.5), (39.0, -0.78, 14.6, 30.0, -2.3),
            (38.8, -0.83, 14.5, 29.8, -1.5), (38.6, -0.85, 14.3, 29.3, -1.7), (38.5, -0.94, 14.3, 29.1, -1.8), (38.3, -0.97, 14.1, 28.9, -1.4),
            (38.1, -0.95, 14.0, 28.8, -1.4), (37.9, -0.99, 13.8, 28.2, -1.8), (37.7, -1.1, 13.7, 28.0, -1.5), (37.5, -1.19, 13.5, 27.7, -1.4),
            (37.3, -1.11, 13.4, 27.6, -1.3), (37.1, -1.07, 13.2, 27.0, -1.6), (36.9, -1.11, 13.1, 26.8, -1.9), (36.7, -1.14, 13.0, 26.6, -1.5),
            (36.4, -1.14, 12.8, 26.4, -1.4), (36.2, -1.13, 12.7, 25.8, -1.8), (36.0, -1.19, 12.5, 25.6, -2.0), (35.8, -1.24, 12.4, 25.3, -1.6),
            (35.5, -1.28, 12.3, 25.1, -1.5), (35.3, -1.3, 12.1, 24.9, -1.4), (35.2, -1.16, 12.0, 24.7, -1.4), (34.9, -1.14, 11.8, 24.1, -1.7),
            (34.8, -1.12, 11.7, 24.0, -1.7), (34.5, -1.19, 11.5, 23.7, -1.5), (34.3, -1.2, 11.4, 23.5, -1.5), (34.0, -1.28, 11.2, 23.2, -1.4),
            (33.8, -1.35, 11.0, 23.0, -1.4), (33.5, -1.42, 10.8, 22.7, -1.4), (33.2, -1.46, 10.7, 22.5, -1.4), (33.0, -1.38, 10.5, 22.2, -1.4),
            (32.8, -1.29, 10.4, 22.0, -1.4), (32.6, -1.27, 10.2, 21.8, -1.3), (32.3, -1.29, 10.1, 21.5, -1.3), (32.0, -1.43, 9.9, 21.2, -1.4),
            (31.7, -1.49, 9.7, 20.9, -1.5), (31.5, -1.49, 9.6, 20.7, -1.5), (31.2, -1.51, 9.4, 20.4, -1.5), (30.9, -1.62, 9.3, 20.2, -1.5),
            (30.6, -1.64, 9.2, 19.8, -1.6), (30.3, -1.67, 9.0, 19.5, -1.7), (30.0, -1.66, 8.9, 19.2, -1.7), (29.7, -1.67, 8.7, 18.9, -1.7),
            (29.3, -1.77, 8.6, 18.5, -1.7), (29.0, -1.83, 8.5, 18.2, -1.7), (28.6, -1.97, 8.2, 18.1, -1.5), (28.2, -2.09, 8.1, 17.7, -1.3),
            (27.9, -2.0, 8.0, 17.5, -1.3), (27.5, -1.98, 7.8, 17.0, -1.8), (27.1, -1.99, 7.7, 16.8, -1.8), (26.7, -2.07, 7.5, 16.3, -2.0),
            (26.4, -2.03, 7.4, 15.9, -2.0), (26.0, -2.0, 7.2, 15.9, -1.5), (25.7, -1.99, 7.1, 15.6, -1.2), (25.2, -1.99, 7.0, 15.6, -1.1),
            (25.0, -1.98, 6.9, 15.3, -1.1), (24.6, -1.96, 6.7, 14.9, -1.5), (24.2, -2.06, 6.5, 14.8, -1.3), (23.8, -2.08, 6.4, 14.5, -1.2),
            (23.5, -1.98, 6.3, 14.1, -1.6), (23.1, -1.95, 6.1, 14.1, -1.2), (22.8, -1.96, 6.0, 13.8, -1.2), (22.5, -1.92, 5.8, 13.5, -1.5),
            (22.1, -1.95, 5.7, 13.5, -1.2), (21.7, -1.98, 5.6, 13.1, -1.1), (21.4, -2.03, 5.5, 12.7, -1.6), (21.0, -2.02, 5.4, 12.4, -1.8),
            (20.6, -2.03, 5.2, 12.0, -1.9), (20.3, -2.0, 5.1, 11.6, -2.0), (19.9, -1.94, 5.0, 11.3, -1.9), (19.6, -1.98, 4.9, 10.9, -1.9),
            (19.2, -1.94, 4.8, 10.6, -1.9), (18.9, -1.94, 4.6, 10.2, -1.9)]


def test_reminds_early_that_the_speed_control_is_off():
  off = LateBrakingWarning(OFF_NEEDED, OFF_REPEAT)
  at = drive(ROLLS_UP, off, step=.05, start=34.1)
  assert len(at) == 1 and 37. <= at[0] <= 38.6
  assert not drive(ROLLS_UP, step=.05, start=34.1)  # the collision warning alone stays silent


def test_the_reminder_is_silent_in_ordinary_traffic():
  for v, a, d, vl, al in ((50, 0., 28., 50, 0.), (50, -1.2, 24., 40, -1.2), (60, -.4, 45., 50, -.3), (40, -1.5, 45., 0, 0.)):
    rows = []
    for _ in range(12):
      rows.append((v, a, d, vl, al))
      d += (vl - v) / 3.6 * .1
      v, vl = max(0., v + a * .36), max(0., vl + al * .36)
    assert not drive(rows, LateBrakingWarning(OFF_NEEDED, OFF_REPEAT))


@pytest.mark.parametrize('enabled,steering,op_long,fcw,off', [
  (True, True, True, True, False), (False, True, True, True, True), (False, False, True, False, False), (False, True, False, False, False)])
def test_who_is_watched(enabled, steering, op_long, fcw, off):
  """The lines of selfdrived: both watch while only the steering assists, a car driven by hand is left alone."""
  source = Path(__file__).parents[2] / 'selfdrived/selfdrived.py'
  method = next(n for n in ast.walk(ast.parse(source.read_text(encoding='utf-8'))) if isinstance(n, ast.FunctionDef) and n.name == 'update_events')
  names = ('now', 'steering_only', 'late_fcw')
  lines = [n for n in method.body if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', None) in names]
  lines += [n for n in method.body if isinstance(n, ast.If) and 'speed_control_off_warning' in ast.unparse(n.test)]
  assert len(lines) == 4
  asked, events = {}, []
  def watch(name):
    return NS(update_live=lambda now, cs, sm, on: asked.setdefault(name, on))
  class Messages(dict):
    def all_checks(self, services):
      return True
  me = NS(enabled=enabled, sm=Messages(carControl=NS(latActive=steering)), CP=NS(openpilotLongitudinalControl=op_long), car_state_time_s=1.,
          late_braking_warning=watch('fcw'), speed_control_off_warning=watch('off'), events=NS(add=events.append))
  exec(compile(ast.Module(body=lines, type_ignores=[]), str(source), 'exec'),
       dict(self=me, CS=None, REPLAY=True, time=None, EventName=NS(speedControlOff='off')))
  assert (bool(asked['fcw']), bool(asked['off'])) == (fcw, off) and events == (['off'] if off else [])
