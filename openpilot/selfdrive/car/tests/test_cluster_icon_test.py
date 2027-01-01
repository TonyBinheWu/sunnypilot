import json
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.car.cluster_icon_test import CODES, ClusterIconTest, IconCode


class Bench:
  def __init__(self, root, car='KIA_EV6'):
    self.root, self.now, self.engaged = root, 100., False
    self.test = ClusterIconTest(NS(carFingerprint=car, passive=False), root, lambda: 99.)
    self.state, self.cs = NS(cluster_scene_slots={'LF': (5., 3., 'car')}), NS(canValid=True, canTimeout=False, gearShifter='park', standstill=True)

  def ask(self, *codes):
    (self.root / 'request.json').write_text(json.dumps({'stamp': self.now, 'codes': codes}))

  def told(self):
    return json.loads((self.root / 'state.json').read_text())

  def run(self, seconds):
    seen = []
    for _ in range(round(seconds * 100)):
      self.now += .01
      self.test.update(self.state, self.cs, self.engaged, self.now)
      code = getattr(self.state.cluster_scene_slots, 'code', None)
      if not seen or seen[-1] != code:
        seen.append(code)
    return seen


def test_all_codes_one_after_the_other_and_the_scene_comes_back(tmp_path):
  bench = Bench(tmp_path)
  assert bench.run(1) == [None]
  bench.ask(*CODES)
  assert [c for c in bench.run(29) if c] == list(CODES)
  assert bench.state.cluster_scene_slots == {'LF': (5., 3., 'car')} and not isinstance(bench.state.cluster_scene_slots, IconCode)
  assert bench.told() == {**bench.told(), 'running': False, 'code': 0, 'reason': 'done'}


def test_a_single_one_and_stop(tmp_path):
  bench = Bench(tmp_path)
  bench.ask(5)
  assert bench.run(5)[-1] == 5 and bench.told()['code'] == 5
  bench.ask(3)
  assert bench.run(5)[-1] == 3
  bench.ask()
  assert bench.run(.3)[-1] is None and bench.told()['reason'] == 'stopped'
  bench.ask(2)
  assert bench.run(10.5)[-1] is None and bench.told()['reason'] == 'done'


@pytest.mark.parametrize('name,value,reason', [
  ('gearShifter', 'drive', 'not_park'), ('standstill', False, 'moving'), ('canValid', False, 'can'), ('engaged', True, 'openpilot')])
def test_only_parked_and_it_ends_at_once(tmp_path, name, value, reason):
  for running in (False, True):
    bench = Bench(tmp_path)
    if running:
      bench.ask(1, 2)
      assert bench.run(1)[-1] == 1
    setattr(bench if name == 'engaged' else bench.cs, name, value)
    if not running:
      bench.ask(1, 2)
    assert bench.run(.3)[-1] is None and bench.told()['reason'] == reason


def test_other_cars_and_other_requests_change_nothing(tmp_path):
  bench = Bench(tmp_path, 'KIA_SORENTO_2024')
  bench.ask(1)
  assert bench.run(1) == [None]
  bench = Bench(tmp_path)
  for codes in ([0], [8], ['1'], [True]):
    bench.ask(*codes)
    assert bench.run(.5) == [None]


def test_an_error_gives_the_cluster_back(tmp_path):
  bench = Bench(tmp_path)
  bench.ask(1)
  bench.run(1)
  bench.cs = None
  assert bench.run(.2)[-1] is None and not bench.test.enabled
