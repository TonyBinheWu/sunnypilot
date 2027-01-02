import json
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.carrot import body_record as record
from openpilot.selfdrive.carrot.server.features import body_record as server


class Store:
  def __init__(self, onroad=True):
    self.onroad = onroad

  def get_bool(self, key):
    return key == 'IsOnroad' and self.onroad


class Car:
  """A driver who follows the page, and a car that answers in one message next to a counter and a sensor."""
  def __init__(self, tmp_path, monkeypatch, items=None):
    monkeypatch.setattr(record, 'PLAN', tmp_path / 'plan.json')
    monkeypatch.setattr(record, 'STATE', tmp_path / 'state.json')
    monkeypatch.setattr(record, 'FILES', tmp_path / 'files')
    self.now, self.bits, self.parked, self.frame, self.store = 100., 0, True, 0, Store()
    self.ask('start', **({'items': items} if items else {}))
    self.recorder = record.Recorder('KIA_EV6', self.now, record.PLAN, record.STATE, record.FILES)

  def ask(self, action, **more):
    server.change(self.store, {'action': action, **more}, self.now)

  def see(self):
    return server.view(self.store, self.now)

  def run(self, seconds):
    for _ in range(round(seconds * 20)):
      self.now += .05
      self.frame += 1
      data = bytes([self.frame % 256, self.frame * 37 % 256]) + self.bits.to_bytes(2, 'little')
      self.recorder.can(self.now, [(0, 0x411, data), (1, 0x100, bytes(8)), (128, 0x411, bytes(4))])
      self.recorder.tick(self.now, self.parked)

  def movements(self, state=None, there=None, back=None, count=6):
    for i in range(count):
      self.run(1.5 + .35 * (i * i % 5))  # nobody keeps time like a counter
      pulse = there if i % 2 == 0 else back
      if state is not None:
        self.bits ^= 1 << state
      if pulse is not None:
        self.bits ^= 1 << pulse
        self.run(.3)
        self.bits ^= 1 << pulse
      self.run(.5)
      self.ask('done', item=self.see()['item'])


@pytest.fixture
def car(tmp_path, monkeypatch):
  return lambda items=None: Car(tmp_path, monkeypatch, items)


def test_it_finds_states_and_pulses_and_says_what_is_missing(car):
  c = car(['window_fl', 'mirrors', 'locks', 'tailgate'])
  c.run(6)
  c.movements(state=3)
  c.movements()
  c.movements(there=5, back=6)
  c.ask('skip', item='tailgate')
  c.run(2)
  seen = c.see()
  assert not seen['active'] and not seen['saving'] and seen['file']
  assert {k: v['result'] for k, v in seen['results'].items()} == {'window_fl': 'found', 'mirrors': 'none', 'locks': 'found', 'tailgate': 'skipped'}
  assert seen['results']['window_fl']['signals'] == [{'bus': 0, 'address': 0x411, 'size': 4, 'bit': 19, 'kind': 'state', 'also': 0}]
  assert [s['kind'] for s in seen['results']['locks']['signals']] == ['there', 'back']
  assert record.read(record.STATE)['saved'] == 100.


def test_one_item_again_keeps_the_others_and_drops_old_files(car, monkeypatch):
  monkeypatch.setattr(server.uuid, 'uuid4', iter([SimpleNamespace(hex=name) for name in ('10', '11', '12')]).__next__)
  c = car(['locks'])
  for state in (1, 2):
    c.run(6)
    c.movements(state=state)
    c.run(2)
    c.ask('start', items=['window_rr'] if state == 1 else ['locks'])
  assert sorted(p.name for p in record.FILES.glob('*')) == ['10.json', '11.json', 'results.json']
  c.run(6)
  c.movements(state=4)
  c.run(2)
  assert sorted(p.name for p in record.FILES.glob('*')) == ['11.json', '12.json', 'results.json']
  assert {k: v['signals'][0]['bit'] for k, v in c.see()['results'].items()} == {'window_rr': 18, 'locks': 20}


def test_a_movement_made_too_early_is_still_found(car):
  c = car(['window_fl'])
  c.run(2)
  c.bits ^= 8
  c.run(4)
  c.ask('done', item='window_fl')
  c.movements(state=3, count=5)
  c.run(2)
  assert c.see()['results']['window_fl']['result'] == 'found'


def test_the_end_right_after_the_last_movement_keeps_it(car):
  c = car(['locks', 'mirrors'])
  c.run(6)
  c.movements(state=3)
  c.ask('end')
  assert c.see()['saving'] and not c.see()['active']
  for action in ('done', 'start'):
    with pytest.raises(server.Refused):
      c.ask(action, item='mirrors')
  c.run(2)
  assert not c.see()['saving'] and c.see()['results']['locks']['result'] == 'found'


def test_the_file_holds_only_bits_that_moved(car):
  c = car(['locks'])
  c.run(6)
  c.movements(state=3)
  c.run(2)
  value = server.collected()
  assert set(value) == {'car', 'items', 'recordings'}
  recording, = value['recordings'].values()
  assert set(recording) == {'car', 'marks', 'changes'} and '0:0x411:4:19' in recording['changes']
  assert all(len(rows) <= record.KEPT for rows in recording['changes'].values()) and '0:0x411:4:0' not in recording['changes']
  assert recording['marks'][0]['from'] == 5.


def test_a_press_too_early_twice_or_not_parked_is_refused(car):
  c = car()
  with pytest.raises(server.Refused, match='not_listening'):
    c.ask('done', item='window_fl')
  c.run(2)
  assert 2.5 < c.see()['wait'] < 3.5
  with pytest.raises(server.Refused, match='wait'):
    c.ask('done', item='window_fl')
  c.run(5)
  c.ask('done', item='window_fl')
  for item, reason in (('window_fl', 'wait'), ('locks', 'invalid')):
    with pytest.raises(server.Refused, match=reason):
      c.ask('done', item=item)
  c.run(2)
  c.parked = False
  c.run(1)
  assert c.see()['parked'] is False
  with pytest.raises(server.Refused, match='not_parked'):
    c.ask('done', item='window_fl')
  c.parked = True
  c.run(1)
  with pytest.raises(server.Refused, match='moved'):
    c.ask('done', item='window_fl')
  assert c.see()['done'] == 0
  c.run(1)
  c.ask('done', item='window_fl')
  assert c.see()['done'] == 1
  c.ask('redo', item='window_fl')
  assert c.see()['done'] == 0


@pytest.mark.parametrize('body', [None, {}, {'action': 'x'}, {'action': 'start', 'items': []}, {'action': 'start', 'items': ['x']},
                                  {'action': 'start', 'items': [[]]}, {'action': 'start', 'items': ['locks', 'locks']}, {'action': 'done', 'item': 'locks'}])
def test_wrong_requests(tmp_path, monkeypatch, body):
  monkeypatch.setattr(record, 'PLAN', tmp_path / 'plan.json')
  with pytest.raises(server.Refused):
    server.change(Store(), body, 100.)


def test_needs_the_car_on_and_is_over_by_itself(car, monkeypatch):
  c = car(['locks'])
  with pytest.raises(server.Refused, match='already_running'):
    c.ask('start')
  monkeypatch.setattr(record, 'clock', lambda: c.now)
  assert record.wanted()
  c.ask('end')
  assert record.wanted()  # until it is saved
  c.run(.1)
  assert not record.wanted()
  c.store.onroad = False
  with pytest.raises(server.Refused, match='car_off'):
    c.ask('start')
  assert not record.running({'start': 100.}, 100. + record.LONGEST)


def test_a_recorder_that_started_again_does_not_judge_what_it_missed(car):
  c = car(['locks', 'mirrors'])
  c.run(6)
  c.movements(state=3, count=4)
  c.recorder = record.Recorder('KIA_EV6', c.now, record.PLAN, record.STATE, record.FILES)
  c.movements(state=3, count=2)
  c.run(2)
  assert c.see()['results'] == {}


def test_counters_and_checksums_are_no_result():
  marks = [{'item': 'tailgate', 'from': 10. * i, 'to': 10. * i + 10} for i in range(6)]
  counter = [(4. + 10.02 * i, i % 2) for i in range(6)]
  hand = [(4. + t, i % 2) for i, t in enumerate((0., 13.1, 21.7, 34.2, 41.5, 55.3))]
  fd = {(0, 9, 32, 200): [(1., 1)]}
  assert record.judge('tailgate', marks, {(0, 1, 8, 20): counter})['result'] == 'none'
  assert record.judge('tailgate', marks, {(0, 1, 8, 20): hand})['result'] == 'found'
  for size, bit in ((8, 3), (8, 13), (32, 22)):
    assert record.judge('tailgate', marks, {(0, 1, size, bit): hand, **fd})['result'] == 'none'
  assert record.judge('tailgate', marks, {(0, 1, 8, 13): hand})['result'] == 'found'  # an older car without CAN FD


def test_changes_that_come_with_anything_are_no_result():
  windows = [{'item': item, 'from': 10. * n + i, 'to': 10. * n + i + 1} for n, item in enumerate(('locks', 'mirrors', 'tailgate')) for i in range(6)]
  rows = [(10. * n + i + .5 + .1 * (i * i % 5 - 2), (i + 1) % 2) for n in range(3) for i in range(6)]
  assert record.judge('locks', windows, {(0, 1, 8, 2): rows})['result'] == 'none'
  assert record.judge('locks', windows, {(0, 1, 8, 2): rows[:6]})['result'] == 'found'
  assert json.dumps(record.judge('locks', windows, {}))
