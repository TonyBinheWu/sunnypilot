"""The view from above while the car waits, and stripes on the path while it brakes."""
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad.scene_overhead import AT, STAGES, WAIT, WAY, BrakeStripes, MIDDLE, Overhead, brake_demand


def car(speed=0., gear='drive', **more):
  return NS(vEgo=speed, gearShifter=gear, aEgo=0., **more)


def run(view, state, seconds, **more):
  return [view.update(state, .05, **more) for _ in range(round(seconds * 20))][-1]


def test_view_rises_after_a_while_and_returns_at_once():
  view = Overhead()
  assert run(view, car(), WAIT - .1) == 0. and run(view, car(), WAY + .3) == 1.
  assert run(view, None, 1.) == 1.                    # a short gap
  assert view.update(car(.5), .05) < 1. and run(view, car(3.), WAY) == 0.
  assert run(view, car(gear='park'), 9.) == run(view, car(gear='reverse'), 9.) == run(view, car(4.), 9.) == 0.
  assert run(view, car(), 9., allowed=False) == 0.


def test_our_car_stays_in_the_picture_on_the_way_up():
  view, seen = Overhead(), []
  for way in np.linspace(0, 1, 25):
    view.way = way
    z, height, horizon = view.camera(-14., 7.6, 60., 2.2)
    seen.append((horizon + height * 740 / (MIDDLE - z), 740 / (MIDDLE - z), horizon + height * 740 / (MIDDLE + 15 - z)))
  middle, size, ahead = zip(*seen, strict=True)
  assert view.camera(-14., 7.6, 60., 2.2)[0] < -14. and middle[-1] == pytest.approx(AT)
  assert max(abs(np.diff(middle))) < 25 and (np.diff(size) < 0).all() and 0 < ahead[-1] < AT
  view.way = 0.
  assert view.camera(-14., 7.6, 60., 2.2) == (-14., 7.6, 60.) and view.heights == 1.


def test_harder_braking_puts_the_stripes_closer():
  stripes, found = BrakeStripes(), {}
  for demand in (.2, 1., 2., 3.5, 1., 0.):
    for _ in range(60):
      stripes.update(demand, .05)
    found[demand, len(found)] = stripes.level, stripes.spacing
  assert [level for level, _ in found.values()] == [0., 1., 1., 1., 1., 0.]
  assert [round(spacing, 1) for _, spacing in found.values()] == [STAGES[0], *STAGES, STAGES[0], STAGES[0]]
  assert stripes.tips(3., 40.) == []


def test_stripes_flow_and_do_not_jump():
  stripes = BrakeStripes()
  for _ in range(40):
    stripes.update(1., .05)
  before = stripes.tips(3., 40.)
  stripes.update(1., .05)
  assert min(abs(before[4] - tip) for tip in stripes.tips(3., 40.)) == pytest.approx(.15, abs=.01)


def test_what_counts_as_braking():
  asked = NS(longActive=True, actuators=NS(accel=-1.4))
  assert brake_demand(car(10.), asked) == 1.4 and brake_demand(car(0.), asked) == 0. and brake_demand(None, asked) == 0.
  slowing = car(10., brakePressed=True)
  slowing.aEgo = -2.
  assert brake_demand(slowing, NS(longActive=False)) == 2.
  slowing.brakePressed = False                        # only rolling
  assert brake_demand(slowing) == 0.
