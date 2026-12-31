import json
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.navigation import takeovers as t


class Drive:
  def __init__(self):
    self.now, self.kept, self.questions = 100., [], []
    self.recorder = t.Takeovers(self.kept.append, lambda number: self.questions.append((round(self.now, 1), number)), lambda: ('route--7', 21))
    self.on = True

  def go(self, seconds, speed=16., brake=False, hand=False, angle=0., wanted=0., accel=0., changing=False, on=None, gear='drive', **lamps):
    self.on = self.on if on is None else on
    for _ in range(round(seconds * 10)):
      self.now += .1
      speed = max(0., speed + accel * .1)
      car = NS(vEgo=speed, aEgo=accel, brakePressed=brake, steeringPressed=hand, steeringAngleDeg=angle, gearShifter=gear,
               leftBlinker=lamps.get('left', False), rightBlinker=False)
      active = self.on and not brake
      control = NS(longActive=active, latActive=self.on, actuators=NS(curvature=-wanted * t.STEER_TO_CURVE))
      self.recorder.update(self.now, 1.7e9 + self.now, car, control, changing)
    return self


def test_braking_harder_than_the_car():
  d = Drive().go(5).go(1.2, brake=True, accel=-3.).go(2, speed=12.4, on=False).go(1, on=True)
  assert [(row['what'], row['segment']) for row in d.kept] == [('brake', 'route--7')]
  assert 56 <= d.kept[0]['speed'] <= 58
  assert d.kept[0]['seconds'] == pytest.approx(.9, abs=.21) and set(d.kept[0]) == {'id', 'time', 'what', 'speed', 'angle', 'segment', 'at', 'seconds'} and d.kept[0]['at'] == 21


def test_turning_the_wheel_against_the_car():
  d = Drive().go(5, angle=3.).go(1, angle=12., hand=True).go(3, angle=3.)
  assert [row['what'] for row in d.kept] == ['steer']


@pytest.mark.parametrize('part', [
  dict(hand=True, angle=1.),                       # the hand only rests on it
  dict(hand=True, angle=12., left=True), dict(hand=True, angle=12., changing=True), dict(hand=True, angle=12., wanted=12.),
  dict(hand=True, angle=12., speed=3.), dict(brake=True, speed=3., accel=-1.),
  dict(brake=True, accel=-.2), dict(brake=True, accel=-3., gear='reverse'),
])
def test_ordinary_driving(part):
  d = Drive().go(5).go(1, **part).go(3)
  assert not d.kept and not d.questions


def test_without_assistance_nothing_is_taken_over():
  d = Drive().go(5, on=False).go(1, brake=True, accel=-4.).go(1, hand=True, angle=30.).go(3)
  assert not d.kept


def test_assistance_that_ends_by_itself_is_noted_but_not_asked():
  d = Drive().go(5).go(5, on=False)
  assert [row['what'] for row in d.kept] == ['off'] and not d.questions
  assert not Drive().go(5).go(3, speed=0., on=False).kept


def test_it_asks_once_the_car_is_calm_and_only_for_a_moment():
  d = Drive().go(5).go(1, hand=True, angle=20.).go(1).go(1, hand=True, angle=20.).go(3, angle=30.)
  assert not d.questions                                      # still in the bend
  d.go(12)
  (asked, number), (ended, nothing) = d.questions
  assert number == d.kept[0]['id'] and nothing is None and ended - asked == pytest.approx(t.ASK_FOR, abs=.2)
  d.go(3).go(1, hand=True, angle=20.).go(20)                  # again within a minute: only in the list
  assert len(d.kept) == 2 and len(d.questions) == 2


def test_no_question_long_after_or_when_the_car_stops():
  d = Drive().go(5).go(1, brake=True, accel=-6.).go(50, speed=0.).go(20)
  assert len(d.kept) == 1 and not d.questions
  d = Drive().go(5).go(1, hand=True, angle=20.).go(5)
  assert len(d.questions) == 1
  d.go(1, speed=0.)
  assert d.questions[-1][1] is None


def test_a_gap_in_the_data_ends_an_event():
  d = Drive().go(5).go(1, hand=True, angle=20.)
  d.now += 5.
  d.go(.2)
  assert len(d.kept) == 1


def test_files_and_answers(tmp_path):
  events, given, now = tmp_path / 'state/t.jsonl', tmp_path / 'state/r.json', tmp_path / 'ask.json'
  assert t.rows(events) == [] and t.answers(given) == {} and t.asked(1., now) is None
  for i in range(t.KEEP + 5):
    t.append({'id': str(i), 'what': 'steer'}, events)
  assert len(t.rows(events)) == t.KEEP and t.rows(events)[-1]['id'] == str(t.KEEP + 4)
  t.answer('200', 'lane', given, events)
  t.answer('201', 'fine', given, events)
  assert t.answers(given) == {'200': 'lane', '201': 'fine'}
  t.answer('200', None, given, events)
  assert t.answers(given) == {'201': 'fine'}
  for number, reason in (('0', 'lane'), ('200', 'x'), ('200', 5)):
    with pytest.raises(ValueError):
      t.answer(number, reason, given, events)
  now.write_text(json.dumps({'id': '7', 'until': 20.}))
  assert t.asked(15., now, {}) == ['7', 5.] and t.asked(15., now, {'7': 'lane'}) is None and t.asked(21., now, {}) is None and t.asked(1., now, {}) is None
  now.write_text('[')
  assert t.asked(15., now, {}) is None


def test_the_minute_that_is_written(tmp_path):
  assert t.recording(tmp_path / 'no') == ('', 0) == t.recording(tmp_path)
  (tmp_path / 'a--0').mkdir()
  assert t.recording(tmp_path) == ('', 0)
  (tmp_path / 'a--0/rlog.lock').touch()
  assert t.recording(tmp_path)[0] == 'a--0' and 0 <= t.recording(tmp_path)[1] < 5
