import json

import numpy as np
import pytest

from openpilot.selfdrive.navigation import bus_signal as module
from openpilot.selfdrive.navigation.bus_signal import Buses, BusSignal

pytest.importorskip('cv2')
AMBER, GREY = (20, 170, 250), (150, 150, 150)
LEFT, RIGHT = (30, 95), (140, 95)


def picture(lit=(), sign=False, jitter=0):
  p = np.full((160, 160, 3), GREY, np.uint8)
  p[20:40, 30:130] = AMBER if sign else (20, 20, 20)
  for x, y in lit:
    p[y:y + 9, x + jitter:x + jitter + 9] = AMBER
  return p


def watch(lamp, seconds=4., every=.1, sign=lambda t: False):
  signal, seen = BusSignal(), []
  for i in range(round(seconds / every)):
    t = 10. + i * every
    seen.append(signal.add(t, picture(lamp(t), sign(t), jitter=i % 3)))
  return seen


def blink(*lamps, period=.7):
  return lambda t: lamps if t % period < period / 2 else ()


def test_left_right_and_hazard_lamps():
  assert watch(blink(LEFT))[-1] == 'left' and watch(blink(RIGHT))[-1] == 'right' and watch(blink(LEFT, RIGHT))[-1] == 'both'
  assert not any(watch(blink(LEFT))[:15])  # not at once


def test_what_is_no_signal():
  assert not any(watch(lambda t: (LEFT,))) and not any(watch(lambda t: ()))
  assert not any(watch(lambda t: (), sign=lambda t: t % .7 < .35))      # the running text above the window
  assert not any(watch(blink(LEFT, period=3.))) and not any(watch(blink(LEFT, period=.2)))
  rng = np.random.default_rng(1)
  assert sum(bool(a) for a in watch(lambda t: (LEFT,) if rng.random() < .5 else (), 30.)) < 8


class Street:
  """A bus 45 m ahead, seen once a second. Box as from 1.3 m above the road."""
  def __init__(self, lamp, speed=8., bus=0., aside=3., ahead=45.):
    self.buses, self.lamp, self.v, self.bus, self.aside = Buses(), lamp, speed, bus, aside
    self.now, self.x, self.at, self.cruise = 10., 0., ahead, speed
    self.log, self.gas = [], False

  def run(self, seconds):
    for i in range(round(seconds * 10)):
      self.now, self.x, self.at = self.now + .1, self.x + self.v * .1, self.at + self.bus * .1
      d = self.at - self.x
      if i % 10 == 0 and d > 6.5:
        w = 2.5 * .85 / d
        row = [.5 + self.aside * .85 / d - w / 2, .5 - .2, w, .2 + 1.95 / d, d, self.aside]
        self.buses.see(self.now, [row], self.x)
      cap = self.buses.update(self.now, self.v, self.x, self.gas, lambda place: picture(self.lamp(self.now)))
      self.v = max(0., self.v + .1 * (1. if cap is None or cap > self.v else max(-2.2, 1.5 * (cap - self.v))))\
        if cap is not None else min(self.cruise, self.v + .1)
      self.log.append((cap, self.v, d))
    return self


def test_a_bus_that_signals_is_let_out_and_not_for_ever():
  street = Street(blink(LEFT)).run(9)
  caps = [row for row in street.log if row[0] is not None]
  assert caps and min(v for _, v, _ in street.log) < 1. and street.log[-1][2] > 8.
  street.bus = 5.
  assert street.run(4).at - street.x > 4. and street.log[-1][1] > 1.  # it is out, we follow
  stays = Street(blink(LEFT)).run(40)
  assert stays.log[-1][0] is None and stays.log[-1][1] > 7.  # it did not leave, we passed it


@pytest.mark.parametrize('more', [
  {'lamp': blink(RIGHT)}, {'lamp': blink(LEFT, RIGHT)}, {'lamp': lambda t: ()}, {'lamp': blink(LEFT), 'bus': 6.}, {'lamp': blink(LEFT), 'aside': .3},
  {'lamp': blink(LEFT), 'aside': -3.}, {'lamp': blink(LEFT), 'speed': 18.},
])
def test_nothing_is_done(more):
  assert all(row[0] is None for row in Street(**more).run(8).log)


@pytest.mark.parametrize('speed,ahead', [(5.5, 30.), (8., 45.), (9.5, 60.)])
def test_it_stays_behind_a_bus_that_signals(speed, ahead):
  street = Street(blink(LEFT), speed=speed, ahead=ahead).run(9)
  assert min(d for _, _, d in street.log) > 8. and street.log[-1][0] is not None
  brakes = [b[1] - a[1] for a, b in zip(street.log, street.log[1:], strict=False)]
  assert min(brakes) > -.23


def test_too_late_or_with_gas_it_goes_on():
  assert all(row[0] is None for row in Street(blink(LEFT), speed=12., ahead=40.).run(8).log)
  street = Street(blink(LEFT)).run(3.5)
  assert street.log[-1][0] is not None
  street.gas = True
  assert street.run(1).log[-1][0] is None
  street.gas = False
  assert street.run(1).log[-1][0] is None  # and it stays so


def test_old_or_odd_rows_are_none(tmp_path):
  path = tmp_path / 'scene.json'
  assert module.read(10., path) == (None, ())
  path.write_text(json.dumps({'buses': [9.5, [[.5, .4, .1, .2, 20., 3.]]]}))
  assert module.read(10., path)[0] == 9.5 and module.read(12., path) == (None, ())
  path.write_text(json.dumps({'buses': [9.5, [[.5, .4]]]}))
  assert module.read(10., path) == (None, ())


def test_only_buses_seen_whole():
  place = lambda box: (20., 3.)  # noqa: E731
  assert module.boxes([('bus', (.5, .4, .1, .2)), ('car', (.5, .4, .1, .2)), ('bus', (.9, .4, .1, .2))], place) == [[.5, .4, .1, .2, 20., 3.]]
  assert module.boxes([('bus', (.5, .4, .1, .2))], lambda box: None) == []
