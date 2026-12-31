"""The torque table of a car from its own drives: a simulated EPS whose true table is known."""
import json
import math

import numpy as np
import pytest

from opendbc.car.hyundai.values import CAR
from openpilot.selfdrive.controls.lib import ev6_angle_servo as servo, hkg_servo, servo_measure
from openpilot.selfdrive.controls.tests.test_ev6_angle_servo_integration import Store, car_params

LIMIT = 384.


@pytest.fixture
def sorento(monkeypatch, tmp_path):
  local = tmp_path / 'local.json'
  monkeypatch.setattr(servo_measure, 'LOCAL_FILE', str(local))
  monkeypatch.setattr(servo_measure, 'SHIPPED_FILE', str(tmp_path / 'shipped.json'))
  return car_params(CAR.KIA_SORENTO_2024), local


def drive(base, speed, seed, seconds=40, stiffness=1.4, viscous=1.2, friction=0.8, delay=12, tables=None, noise=True, wild=1.):
  """Hands-off curves with the servo of `tables`. Returns rows of a log and the tracking error."""
  rng = np.random.default_rng(seed)
  k, c, f = (np.interp(speed, servo.SPEEDS, row) * scale / LIMIT for row, scale in
             ((base.stiffness, stiffness), (base.viscous, viscous), (base.friction, friction)))
  use = tables or base
  controller = servo.AngleServo(tables=servo.Tables(*([x / LIMIT for x in row] for row in use[:4]),
                                                    [x / LIMIT / e for x, e in zip(use.stiffness, servo.STIFFNESS, strict=True)]))
  size, periods, phases = wild * 130. / speed, rng.uniform(7., 18., 3), rng.uniform(0., 6.28, 3)
  angle = rate = 0.
  torques, rows, errors = [0.] * delay, [], []
  for i in range(seconds * 100):
    controller.feed(min(1., i / 300) * size * sum(math.sin(6.28 * i / 100 / p + q) for p, q in zip(periods, phases, strict=True)) / 2)
    roll = 0.02 * math.sin(i / 700.)
    torque, wanted = controller.update(round(angle, 1), speed, roll, 31, False)
    last = torques[-1]
    low, high = (last - .026, last + .006) if last > 0 else (last - .006, last + .026)  # rises by 2, falls by 10 CAN units
    torques.append(float(np.clip(torque, low, high)))
    push = np.interp(speed, servo.SPEEDS, base.roll) / LIMIT * roll
    for _ in range(4):
      drag = f * math.tanh(rate / 1.5) / rate if abs(rate) > 1e-6 else f / 1.5
      rate = (rate + .0025 * (torques[-1 - delay] - k * angle - push) / .0006) / (1 + .0025 * (c + drag) / .0006)
      angle += .0025 * rate
    rows.append((speed, round(angle, 1) + (rng.normal(0, .02) if noise else 0), round(torques[-1] * LIMIT), rng.normal(0, 8) if noise else 0, roll))
    errors.append(wanted - angle)
  return np.array(rows), float(np.sqrt(np.mean(np.square(errors[500:]))))


def chunks_of(base, speeds, **car):
  return [servo_measure.chunk([drive(base, v, i * 7 + j, **car)[0]], base) for i, v in enumerate(speeds) for j in range(3)]


SPEEDS = [6.5, 8., 9.5, 11., 12.5, 14., 15.5, 17., 18.5]


def test_the_true_table_comes_out_and_steers_better_than_the_estimate(sorento):
  cp, local = sorento
  base = hkg_servo.can_tables(cp)
  result = servo_measure.measure(chunks_of(base, SPEEDS), base, hkg_servo.reference(cp))
  assert result['problem'] is None
  inside = slice(1, 6)
  assert np.array(result['scales'][inside]) == pytest.approx(1.4, abs=.12)
  assert np.array(result['tables']['stiffness'][inside]) == pytest.approx(np.array(base.stiffness[inside]) * 1.4, rel=.1)

  before = hkg_servo.tables(cp, Store())
  servo_measure.write(str(local), hkg_servo.name(cp), servo_measure.entry(result))
  own = hkg_servo.own_tables(cp)
  after = hkg_servo.tables(cp, Store())
  assert after.stiffness[3] == pytest.approx(before.stiffness[3] * result['scales'][3], rel=1e-3)
  assert after.gain[3] == pytest.approx(min(before.gain[3] * result['scales'][3], hkg_servo.HIGHEST * 330 / 270), rel=.05)
  for speed in (8., 12.5, 18.5):
    assert drive(base, speed, 99, tables=own, noise=False)[1] < drive(base, speed, 99, noise=False)[1]


def test_too_little_one_segment_or_straight_driving_gives_no_table(sorento):
  base, reference = hkg_servo.can_tables(sorento[0]), hkg_servo.reference(sorento[0])
  assert servo_measure.measure([], base, reference)['problem']
  few = chunks_of(base, [9.5])
  assert servo_measure.measure(few[:1], base, reference)['problem']
  assert servo_measure.measure(few, base, reference)['problem']  # one speed is not a table
  straight = drive(base, 20., 1)[0]
  straight[:, 1] *= .05
  assert servo_measure.chunk([straight], base) is None


def test_a_car_far_from_the_estimate_gives_no_table(sorento):
  base, reference = hkg_servo.can_tables(sorento[0]), hkg_servo.reference(sorento[0])
  result = servo_measure.measure(chunks_of(base, SPEEDS[::2], stiffness=2.6), base, reference)
  assert '差太多' in result['problem']


@pytest.mark.parametrize('damage', ['not json', 'version', 'short', 'nan', 'huge', 'negative', 'text', 'other car'])
def test_a_damaged_file_leaves_the_estimate(sorento, damage):
  cp, local = sorento
  base, name = hkg_servo.can_tables(cp), hkg_servo.name(cp)
  value = {'tables': {k: list(row) for k, row in zip(servo_measure.ROWS, base[:4], strict=True)}}
  estimate = hkg_servo.tables(cp, Store())
  row = value['tables']['stiffness']
  if damage == 'short':
    row.pop()
  elif damage in ('nan', 'huge', 'negative', 'text'):
    row[2] = {'nan': float('nan'), 'huge': row[2] * 3, 'negative': -row[2], 'text': 'x'}[damage]
  servo_measure.write(str(local), 'other' if damage == 'other car' else name, value)
  if damage == 'not json':
    local.write_text('{"version": 1, "cars"')
  elif damage == 'version':
    local.write_text(json.dumps(json.loads(local.read_text()) | {'version': 99}))
  assert hkg_servo.own_tables(cp) is None and hkg_servo.tables(cp, Store()) == estimate


def test_the_own_table_goes_first_can_be_removed_and_never_touches_the_ev6(sorento, tmp_path):
  cp, local = sorento
  base, name = hkg_servo.can_tables(cp), hkg_servo.name(cp)
  def value(scale):
    return {'tables': {k: [x * scale for x in row] for k, row in zip(servo_measure.ROWS, base[:4], strict=True)}}
  servo_measure.write(servo_measure.SHIPPED_FILE, name, value(1.2))
  assert hkg_servo.own_tables(cp).stiffness[0] == pytest.approx(base.stiffness[0] * 1.2)
  servo_measure.write(str(local), name, value(.8))
  assert hkg_servo.own_tables(cp).stiffness[0] == pytest.approx(base.stiffness[0] * .8)
  servo_measure.write(str(local), name, None)
  assert hkg_servo.own_tables(cp).stiffness[0] == pytest.approx(base.stiffness[0] * 1.2)
  ev6 = car_params(CAR.KIA_EV6)
  servo_measure.write(str(local), hkg_servo.name(ev6), value(1.5))
  assert hkg_servo.own_tables(ev6) is None
  assert hkg_servo.mode(cp, Store(Ev6AngleServo=2)) == servo.TO_85  # measured, but still held to 85 km/h


def test_the_table_follows_the_torque_limit(sorento):
  cp, local = sorento
  base = hkg_servo.can_tables(cp)
  servo_measure.write(str(local), hkg_servo.name(cp), {'tables': {k: list(row) for k, row in zip(servo_measure.ROWS, base[:4], strict=True)}})
  full, half = hkg_servo.tables(cp, Store(CustomSteerMax=300)), hkg_servo.tables(cp, Store(CustomSteerMax=150))
  assert half.stiffness == pytest.approx([2 * k for k in full.stiffness])
  assert max(half.gain) <= hkg_servo.HIGHEST * 384 / 150


def test_nothing_is_shipped_that_does_not_fit():
  for name, value in servo_measure.read(servo_measure.SHIPPED_FILE).items():
    matches = [car_params(c) for c in CAR if hkg_servo.supported(car_params(c)) and hkg_servo.name(car_params(c)) == name]
    assert matches and servo_measure.checked(value, hkg_servo.can_tables(matches[0])) is not None
