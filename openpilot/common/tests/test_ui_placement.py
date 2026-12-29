import pytest

from openpilot.common.display_scheduling import C4UiPlacement


class Device:
  """wait: share of the time the screen waits on each core; busy: load of core 7; model: execution time by core."""
  def __init__(self, wait=(.68, .1), busy=.38, model=(.042, .042)):
    self.wait, self.busy, self.model = dict(zip((6, 7), wait, strict=True)), busy, dict(zip((6, 7), model, strict=True))
    self.now, self.waited, self.ticks, self.dropped = 100., 0., 0., False
    self.used, self.events = 0., []
    self.placement = C4UiPlacement(times=lambda core: (self.used, self.ticks), waited=lambda: self.waited,
                                   log=lambda name, **data: self.events.append((data['core'], data['reason'])))

  def run(self, seconds, onroad=True):
    cores = []
    for _ in range(round(seconds * 10)):
      self.now += .1
      core = self.placement.core
      self.waited += .1e9 * self.wait[core]
      self.ticks += 10
      self.used += 10 * self.busy
      cores.append(self.placement.update(self.now, onroad, self.model[core], self.dropped))
    return cores


def test_a_waiting_screen_moves_to_the_core_with_room_and_stays():
  device = Device()
  device.run(12)
  assert set(device.run(600)) == {7}
  assert device.events == [(7, 'waiting')]


@pytest.mark.parametrize('change', [dict(wait=(.1, .1)), dict(busy=.8)])
def test_it_does_not_move_without_need_or_room(change):
  assert set(Device(**change).run(300)) == {6}


@pytest.mark.parametrize('change,reason', [(dict(wait=(.68, .66)), 'no_gain'), (dict(model=(.042, .045)), 'model_slower')])
def test_a_move_that_does_not_help_is_undone_and_tried_less_and_less(change, reason):
  device = Device(**change)
  cores = device.run(1800)
  assert {e for e in device.events if e[0] == 6} == {(6, reason)}
  assert cores.count(7) < .1 * len(cores)
  assert 4 <= device.placement.failures <= 7


def test_a_late_model_gets_its_core_back_at_once():
  device = Device()
  device.run(30)
  device.dropped = True
  assert device.run(.1) == [6]
  assert set(device.run(120)) == {6}  # and nothing is tried while the model is not well


def test_parking_starts_again_and_unreadable_counters_keep_the_usual_core():
  device = Device()
  device.run(30)
  assert device.run(.1, onroad=False) == [6]
  assert device.placement.failures == 0
  device.placement.times = lambda core: None
  assert set(device.run(60)) == {6}
  device = Device()
  device.run(30)
  device.placement.waited = lambda: None
  assert device.run(12)[-1] == 6
