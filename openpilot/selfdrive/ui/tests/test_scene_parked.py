"""Parked cars stand in their spaces, hidden spaces are added, and only what was looked at is called free."""
from math import pi
from pathlib import Path

import pytest

from openpilot.selfdrive.ui.onroad.scene_parked import FREE, MARKED, NEAREST, TAKEN, ParkingLot, center, merged, shape
from openpilot.selfdrive.ui.onroad.scene_parking import moved


def space(x, near=3., side=1, width=2.5, depth=5.3, slant=0.):
  return [(x, side * near), (x + slant, side * (near + depth)), (x + width + slant, side * (near + depth)), (x + width, side * near)]


def car(x, y=5.5, heading=0., kind='car'):
  """A car across our way is as deep as it is wide: x is where it begins."""
  return kind, x, y, heading


def run(lot, painted, vehicles, seconds=1.2, start=0., speed=0., turn=0.):
  now = start
  while now < start + seconds:
    rows, drawn = lot.arrange(painted, vehicles, now, speed, turn)
    now += .1
  return rows, drawn, now


@pytest.mark.parametrize('side', [1, -1])
def test_a_parked_car_is_turned_into_its_space(side):
  painted = {1: space(6., side=side), 2: space(8.5, side=side)}
  rows, drawn, _ = run(ParkingLot(), painted, [car(6.3, side * 5.2)])
  kind, x, y, heading = rows[1].vehicle
  assert (kind, x, y) == ('car', pytest.approx(7.25), pytest.approx(side * 5.65))
  assert heading == pytest.approx(side * pi / 2)  # nose first, not along our way as the sensor row said
  assert drawn == {0} and rows[1].state == TAKEN and rows[2].vehicle is None


def test_slanted_and_parallel_spaces_keep_their_own_direction():
  rows, _, _ = run(ParkingLot(), {1: space(6., slant=3.)}, [car(6.8, 5.6, None)])
  assert rows[1].vehicle[3] == pytest.approx(shape(space(6., slant=3.))[0]) and .9 < rows[1].vehicle[3] < 1.2
  along = [(5., 2.5), (10.6, 2.5), (10.6, 4.8), (5., 4.8)]
  assert run(ParkingLot(), {1: along}, [car(5.4, 3.6)])[0][1].vehicle[3] == pytest.approx(0., abs=.01)


def test_a_measured_front_is_believed():
  rows, _, _ = run(ParkingLot(), {1: space(6.)}, [car(6.3, 5.4, -pi / 2)])
  assert rows[1].vehicle[3] == pytest.approx(-pi / 2)


def test_free_spaces_are_marked_after_a_look_and_the_nearest_stands_out():
  painted = {1: space(5.), 2: space(7.5), 3: space(10.)}
  lot = ParkingLot()
  rows, _, now = run(lot, painted, [car(5.3)], .5)
  assert {rows[n].state for n in (2, 3)} == {MARKED}
  rows, _, _ = run(lot, painted, [car(5.3)], 2., now)
  assert [rows[n].state for n in (1, 2, 3)] == [TAKEN, NEAREST, FREE]
  assert run(ParkingLot(), {1: space(-6.)}, [], 5.)[0][1].state == MARKED  # behind us, never looked at
  assert run(ParkingLot(), {1: [(-3.4, -1.3), (1.9, -1.3), (1.9, 1.3), (-3.4, 1.3)]}, [], 5.)[0][1].state == MARKED  # we stand in it


def test_a_taken_space_stays_taken_out_of_sight_and_is_freed_by_a_look():
  lot, painted = ParkingLot(), {1: space(4.)}
  _, _, now = run(lot, painted, [car(4.3)])
  rows, _, now = run(lot, {1: space(-1.)}, [], 20., now)
  assert rows[1].state == TAKEN and rows[1].vehicle[0] == 'car'
  rows, _, now = run(lot, {1: space(7.)}, [], 1., now)
  assert rows[1].state == TAKEN
  assert run(lot, {1: space(7.)}, [], 4., now)[0][1].state == NEAREST


def test_one_car_takes_one_space_and_two_readings_draw_one_car():
  painted = {1: space(6.), 2: space(8.5)}
  rows, drawn, _ = run(ParkingLot(), painted, [car(6.4), car(6.9, 5.9)])
  assert rows[2].vehicle is None or rows[1].vehicle is None or drawn == {0, 1}
  assert len(merged([car(6.4), car(6.9, 5.9), car(9.)])) == 2


def test_the_space_hidden_under_a_car_is_added_next_to_the_painted_ones():
  lot = ParkingLot()
  rows, drawn, now = run(lot, {1: space(5.), 2: space(7.5)}, [car(10.3)])
  added = [row for number, row in rows.items() if number < 0]
  assert len(added) == 1 and drawn == {0} and center(added[0].corners) == pytest.approx((11.25, 5.65), abs=.05)
  assert added[0].state == TAKEN
  # The car leaves: nothing painted was seen there, so no free space is made up
  rows, _, now = run(lot, {1: space(5.), 2: space(7.5)}, [], 4., now)
  assert set(rows) == {1, 2}


def test_painted_space_takes_over_from_the_added_one():
  lot = ParkingLot()
  _, _, now = run(lot, {1: space(5.), 2: space(7.5)}, [car(10.3)])
  rows, _, _ = run(lot, {1: space(5.), 2: space(7.5), 3: space(10.)}, [car(10.3)], .2, now)
  assert set(rows) == {1, 2, 3} and rows[3].vehicle is not None


def test_cars_side_by_side_without_any_paint():
  rows, drawn, _ = run(ParkingLot(), {}, [car(5.), car(7.6), car(10.3)])
  assert len(rows) == 3 and drawn == {0, 1, 2}
  assert all(row.vehicle[3] == pytest.approx(pi / 2, abs=.1) and row.state == TAKEN for row in rows.values())


@pytest.mark.parametrize('vehicles', [
  [car(5., 3.6), car(11., 3.6), car(17., 3.6)],                 # a queue beside us
  [car(8., -3.4), car(8., 0.), car(8., 3.4)],                   # side by side at a stop line
  [car(5., 3.3), car(7.6, 3.3), car(10.2, 3.3)],                # one lorry read three times in the next lane
  [car(5., 5.5, kind='motorcycle'), car(7.5, 5.5, kind='motorcycle'), car(10., 5.5, kind='motorcycle')],
  [car(5.), car(7.6)]])
def test_traffic_is_no_row_of_parked_cars(vehicles):
  assert run(ParkingLot(), {}, vehicles)[:2] == ({}, set())


def test_a_car_that_only_passes_is_not_turned():
  lot, now = ParkingLot(), 0.
  for i in range(20):
    rows, drawn = lot.arrange({1: space(6.)}, [car(-2. + i * .9, 4.)], now, 0., 0.)
    now += .1
    assert not drawn and rows[1].vehicle is None


def test_added_spaces_move_with_our_own_car_and_nothing_stays_at_speed():
  lot = ParkingLot()
  painted, vehicles, now = {}, [car(5.), car(7.6), car(10.3)], 0.
  for _ in range(40):
    rows, _ = lot.arrange(painted, vehicles, now, 1., 0.)
    now += .1
    vehicles = [(k, x - .1, y, h) for k, x, y, h in vehicles]
  assert len(rows) == 3
  for (_, x, *_), row in zip(vehicles, sorted(rows.values(), key=lambda r: r.corners[0][0]), strict=True):
    assert center(row.corners)[0] == pytest.approx(x + .9, abs=.35 if x > 1.5 else 1.3)
  assert lot.arrange({}, vehicles, now, 12., 0.) == ({}, set()) and not lot.added


def test_directions_hold_while_we_turn():
  lot, corners, now = ParkingLot(), space(6.), 0.
  run(lot, {1: corners}, [car(6.3)])
  now = 1.2
  for _ in range(30):
    corners = moved(corners, 0., .02)
    rows, _ = lot.arrange({1: corners}, [], now, 0., .2)
    now += .1
  kind, x, y, heading = rows[1].vehicle
  assert (x, y) == pytest.approx(center(corners)) and heading == pytest.approx(pi / 2 + .6 * (1 if corners[1][0] < corners[0][0] else -1), abs=.02)


def test_the_page_uses_the_same_numbers():
  page = Path(__file__).parents[2] / 'carrot/web/src/features/cockpit/driving_intent.js'
  assert "['marked', 'taken', 'nearest', 'free'][state]" in page.read_text(encoding='utf-8')
  assert (MARKED, TAKEN, NEAREST, FREE) == (0, 1, 2, 3)


@pytest.mark.parametrize('profile', ['c3x', 'c4'])
def test_the_device_draws_the_car_in_its_space_and_a_sign_on_each_free_one(profile):
  import pyray as rl
  from openpilot.selfdrive.ui.layout_profile import device_layout
  from openpilot.selfdrive.ui.onroad.reality_scene import RealityScene
  view = RealityScene(device_layout(profile), compact_chase=True)
  view.solid, view.lot_motion, view.spaces = object(), (0., 0.), {1: space(6.), 2: space(8.5), 3: space(11.)}
  for i in range(60):
    view.geometry(rl.Rectangle(0, 0, 476, 240), None, None, car_ok=True, objects=[('car', 6.3, 5.4, None)], now=10 + i * .05)
  (kind, z, x, heading, *_), = view.solids
  assert kind == 'car' and x == pytest.approx(5.65) and heading == pytest.approx(pi / 2)
  assert [nearest for *_, nearest in sorted(view.free, key=lambda f: f[1])] == [True, False]
  assert min(f[1] for f in view.free) - z == pytest.approx(2.5)  # the car stands in the middle of the drawn space
