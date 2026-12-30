from openpilot.selfdrive.ui.beside_zone import BesideZones


def run(zones, left, right, vehicles, seconds):
  for _ in range(round(seconds / .05)):
    level = zones.update(left, right, vehicles, .05)
  return level


def test_the_place_is_marked_only_while_nothing_is_drawn_there():
  zones = BesideZones()
  assert run(zones, True, False, [], 1.) == {-1: 1., 1: 0.}
  assert run(zones, True, False, [(-4., -3.4)], .5)[-1] == 0.
  assert run(zones, True, False, [], .5)[-1] == 0.       # it has just gone, no flicker
  assert run(zones, True, False, [], 1.)[-1] == 1.
  assert run(zones, True, True, [(20., -3.4), (-30., 3.4), (-4., 0.)], 1.) == {-1: 1., 1: 1.}  # these are not beside us
  assert run(zones, False, False, [], 1.) == {-1: 0., 1: 0.}
