import json
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.carrot import parking_record as record
from openpilot.selfdrive.carrot.server.features import parking_record as server


class Store:
  def __init__(self, onroad=True):
    self.onroad = onroad

  def get(self, key):
    return 'route--a' if key == 'CurrentRoute' else None

  def get_bool(self, key):
    return key == 'IsOnroad' and self.onroad


@pytest.fixture
def files(tmp_path, monkeypatch):
  monkeypatch.setattr(record, 'PLAN', tmp_path / 'plan.json')
  monkeypatch.setattr(record, 'STATE', tmp_path / 'state.json')
  logs = tmp_path / 'logs'
  for name in ('route--a--2', 'route--a--10', 'other--b--99', 'boot'):
    (logs / name).mkdir(parents=True)
  monkeypatch.setattr(server, 'place', lambda params: (str(logs), 'route--a', record.newest_segment(logs, 'route--a')))
  return logs


def test_session_marks_and_segments(files):
  store = Store()
  with pytest.raises(server.Refused, match='not_running'):
    server.change(store, {'action': 'mark', 'step': 'lamps', 'result': 'running'}, 100.)
  server.change(store, {'action': 'start'}, 100.)
  assert record.running(record.read(record.PLAN), 101.)
  with pytest.raises(server.Refused, match='already_running'):
    server.change(store, {'action': 'start'}, 101.)
  server.change(store, {'action': 'mark', 'step': 'back_left', 'result': 'running'}, 105.)
  (files / 'route--a--11').mkdir()
  seen = server.view(store, 106.)
  assert seen['active'] and not seen['logging'] and (seen['first'], seen['last']) == (10, 11)
  server.change(store, {'action': 'end'}, 120.)
  seen = server.view(store, 121.)
  assert not seen['active'] and seen['marks'] == [{'t': 105., 'step': 'back_left', 'result': 'running'}]


@pytest.mark.parametrize('body', [None, {}, {'action': 'mark', 'step': 'x', 'result': 'done'}, {'action': 'mark', 'step': 'box', 'result': 'x'},
                                  {'action': 'mark', 'step': [], 'result': 'done'}])
def test_wrong_requests_are_refused(files, body):
  server.change(Store(), {'action': 'start'}, 100.)
  with pytest.raises(server.Refused):
    server.change(Store(), body, 101.)


def test_needs_the_car_on_and_ends_by_itself(files):
  with pytest.raises(server.Refused, match='car_off'):
    server.change(Store(False), {'action': 'start'}, 100.)
  server.change(Store(), {'action': 'start'}, 100.)
  plan = record.read(record.PLAN)
  assert not record.running(plan, 100. + record.LONGEST) and not record.running(plan, 50.)  # 50: after a restart of the device


def test_recorder_repeats_the_plan_and_logs_the_end(tmp_path):
  plan, sent = tmp_path / 'p.json', []
  recorder = record.Recorder(lambda **k: sent.append(k), plan, tmp_path / 's.json')
  record.write(plan, {'start': 1., 'marks': []})
  car = SimpleNamespace(vEgo=.5, gearShifter='reverse')
  assert all(recorder.tick(1. + i * .1, car) for i in range(250))
  assert len(sent) == 3
  recorder.picture('wide', 5, 6, b'x')
  assert record.read(tmp_path / 's.json')['gear'] == 'reverse'
  record.write(plan, {'start': 1., 'marks': [], 'end': 27.})
  assert not recorder.tick(27., car)
  assert json.loads(sent[-1]['info'])['plan']['end'] == 27.


def test_picture_and_log_message():
  np, cv2 = pytest.importorskip('numpy'), pytest.importorskip('cv2')
  import openpilot.cereal.messaging as messaging
  from openpilot.cereal.services import SERVICE_LIST
  w, h, stride = 1928, 1208, 2048
  data = np.zeros(stride * (h + 8) + stride * h // 2, np.uint8)
  offset = stride * (h + 8)
  data[:offset] = 76
  data[offset::2], data[offset + 1::2] = 84, 255  # red
  jpeg = record.small_picture(SimpleNamespace(data=data, width=w, height=h, stride=stride, uv_offset=offset))
  picture = cv2.imdecode(np.frombuffer(jpeg, np.uint8), 1)
  blue, _, red = picture.reshape(-1, 3).mean(axis=0)
  assert picture.shape == (400, 640, 3) and red > 200 and blue < 60
  msg = messaging.new_message('parkingRecord', valid=True)
  msg.parkingRecord.jpeg, msg.parkingRecord.camera = jpeg, 'wide'
  assert SERVICE_LIST['parkingRecord'].should_log
  assert messaging.log_from_bytes(msg.to_bytes()).parkingRecord.jpeg == jpeg
