"""What is very close around our own car: when it is shown, and that nothing is shown while nothing is known."""
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.ui import near_car
from openpilot.selfdrive.ui.near_car import NearCar, NearView

ZONES = [2, 1, 0, 0, 3, 0]


def car(kph, gear='drive'):
  return NS(vEgo=kph / 3.6, gearShifter=gear)


@pytest.mark.parametrize('kph,gear,zones,shown', [
  (5, 'drive', ZONES, (2, 1, 0, None, None, None)), (0, 'neutral', ZONES, (2, 1, 0, None, None, None)), (3, 'reverse', ZONES, tuple(ZONES)),
  (0, 'park', ZONES, None), (5, 'drive', None, None), (25, 'drive', ZONES, None), (3, 'drive', [0] * 6, (0, 0, 0, None, None, None))])
def test_the_zones_of_the_way_we_go(kph, gear, zones, shown):
  assert NearCar().update(0., car(kph, gear), zones, ())[0] == shown


def test_nothing_without_the_car():
  assert NearCar().update(0., None, ZONES, [(None, -2., 2.)]) == (None, (False, False))


def run(near, seconds, kph, vehicles, start=0., zones=None):
  for i in range(round(seconds * 20)):
    _, sides = near.update(start + i * .05, car(kph), zones, vehicles)
  return sides


@pytest.mark.parametrize('row,sides', [
  ((None, -2., 2.6), (False, True)), ((None, -2., -2.6), (True, False)),
  ((None, -2., 3.4), (False, False)),       # the next lane, as usual
  (('truck', -2., 3.), (False, True)),      # a wider one is closer at the same place
  (('motorcycle', -2., 2.6), (False, False)), (('motorcycle', -2., 2.1), (False, True)),
  ((None, 6., 2.6), (False, False)), ((None, -9., 2.6), (False, False))])
def test_a_vehicle_closer_than_in_the_next_lane(row, sides):
  assert run(NearCar(), 1, 40, [row]) == sides


def test_it_needs_a_moment_stays_steady_and_goes_with_the_measurement():
  near = NearCar()
  assert run(near, .15, 40, [(None, -2., 2.6)]) == (False, False)
  assert run(near, .5, 40, [(None, -2., 2.6)], .15) == (False, True)
  assert run(near, 1, 40, [(None, -2., 2.95)], .65) == (False, True)   # no flicker at the limit
  assert run(near, .2, 40, [], 1.65) == (False, True)
  assert run(near, .3, 40, [], 1.85) == (False, False)
  assert run(near, 1, 40, [(None, -2., 2.95)], 3.) == (False, False)


@pytest.mark.parametrize('kph,zones', [(5, None), (70, None), (12, [0] * 6)])
def test_no_line_outside_of_city_speed_or_beside_the_sensors(kph, zones):
  assert run(NearCar(), 1, kph, [(None, -2., 2.6)], zones=zones) == (False, False)


def test_the_sensors_are_only_read_at_walking_pace_and_in_cars_that_have_them(monkeypatch):
  made = []
  monkeypatch.setattr('openpilot.selfdrive.ui.parking_sensors.sensor_bus', lambda cp: cp.bus)
  monkeypatch.setattr('openpilot.selfdrive.ui.parking_sensors.ParkingSensors', lambda bus: made.append(bus) or NS(read=lambda now: ZONES))
  view = NearView()
  assert view.read(NS(bus=0), car(40), 0.) is None and view.read(NS(bus=0), None, 0.) is None and view.read(None, car(5), 0.) is None and not made
  assert view.read(NS(bus=0), car(5), 0.) == ZONES and view.read(NS(bus=0), car(5), 1.) == ZONES and made == [0]
  assert NearView().read(NS(bus=None), car(5), 0.) is None


def test_it_fades_and_draws_more_bands_the_nearer_something_is():
  view, strips = NearView(), []
  view.draw(lambda *a: strips.append(a), True)
  assert not strips
  for i in range(6):
    view.update(i * .05, car(5), [3, 1, 0, 0, 0, 0], (), .05)
  view.draw(lambda *a: strips.append(a), True)
  assert len(strips) == 9 and [c for _, c, _ in strips].count(0xE8231C) == 3 and [c for _, c, _ in strips].count(0xF2C200) == 1
  assert all(x > 2.3 - .6 + near_car.AHEAD for rows, *_ in strips for row in rows for x, _ in row) and not view.backing
  for i in range(3):
    view.update(.3 + i * .05, car(5), None, (), .05)
  assert 0 < view.level < 1  # the last picture goes, it is no new one
  for i in range(3):
    view.update(.5 + i * .05, car(5), None, (), .05)
  strips.clear()
  view.draw(lambda *a: strips.append(a), True)
  assert not strips
  view.update(1., car(3, 'reverse'), ZONES, (), .05)
  assert view.backing


def test_the_cockpit_draws_the_same():
  import re
  from pathlib import Path
  text = (Path(near_car.__file__).parents[1] / 'carrot/web/src/features/cockpit/reverse_view.js').read_text(encoding='utf-8')
  numbers = dict(re.findall(r'(CORNER|FIRST|BAND|NEXT|REAR|HALF)=(-?[\d.]+)', text))
  assert {k: float(v) for k, v in numbers.items()} == {k: getattr(near_car, k) for k in numbers} and len(numbers) == 6
  assert f'AHEAD={near_car.AHEAD},WIDER=.4;' in text and near_car.WIDER == .4
  assert all(f"'#{c:06x}'" in text for c in near_car.LEVELS[1:]) and '.24+.2*' in text
