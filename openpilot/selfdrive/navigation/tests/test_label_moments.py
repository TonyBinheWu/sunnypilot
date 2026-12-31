import json
from types import SimpleNamespace as NS

from openpilot.selfdrive.navigation.label_moments import LabelMoments, disagreements
from tools.model_training.list_label_moments import moments


def told(kind, d, right, source='corner180', measured=True):
  return NS(radarSource=source, measured=measured, dRel=d, yRel=-right, objectKind=kind)


def test_what_disagrees():
  assert disagreements([], [told(3, 15., -3.)]) == {'scooter_missed': (15., -3.)}
  assert disagreements([('car', 15.5, -3.2)], [told(3, 15., -3.)]) == {'scooter_as_other': (15., -3.)}
  assert disagreements([('motorcycle', 15.5, -3.2)], [told(3, 15., -3.)]) == {}
  assert disagreements([('person', 15.5, -3.2)], [told(3, 15., -3.)]) == {}  # a rider
  assert disagreements([('motorcycle', 15.5, -3.2)], [told(2, 15., -3.)]) == {'scooter_told_as_car': (15.5, -3.2)}
  assert disagreements([], [told(5, 9., 2.), told(1, 20., 0.)]) == {'person_told': (9., 2.), 'large_told': (20., 0.)}
  for other in (told(3, 50., 0.), told(3, 15., 9.), told(3, 15., 0., 'corner430'), told(3, 15., 0., measured=False), told(2, 15., 0.)):
    assert disagreements([], [other]) == {}


def test_a_moment_has_to_last_and_is_marked_once():
  sent = []
  labels = LabelMoments(sent.append)
  for i in range(20):  # a picture every second, nothing in between
    labels.update(i * .5, [] if i % 2 == 0 else None, [told(3, 15., -3.)], 12.)
  assert sent == [{'what': 'scooter_missed', 'ahead': 15., 'right': -3., 'speed': 12.}]
  labels.update(40., [], [told(3, 15., -3.)], 12.)  # long after: starts again
  assert len(sent) == 1


def test_a_line_that_keeps_changing():
  sent = []
  labels = LabelMoments(sent.append)
  for i, code in enumerate((10, 11, 2, 10, 11)):
    labels.lines((10, code), i * .5)
  assert sent == [{'what': 'line_unsure', 'side': 'right'}]


def test_the_list_of_a_drive():
  def event(kind, t, value):
    return NS(which=lambda: kind, logMonoTime=int(t * 1e9), **{kind: value})
  text = json.dumps({'msg': {'event': 'label_moment', 'what': 'scooter_missed', 'ahead': 15.}})
  log = [event('initData', 10., None), event('roadCameraState', 11., NS(frameId=77)), event('logMessage', 12.5, text),
         event('logMessage', 13., 'label_moment broken'), event('logMessage', 14., json.dumps({'msg': 'label_moment as text'}))]
  assert list(moments(log)) == [{'seconds': 2.5, 'frame': 77, 'what': 'scooter_missed', 'ahead': 15.}]
