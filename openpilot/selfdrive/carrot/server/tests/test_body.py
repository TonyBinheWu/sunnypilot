import asyncio
import json
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.car import body_control, body_state
from openpilot.selfdrive.carrot.server.features import body
from openpilot.sunnypilot.formosalink.remote_move import PinStore

PIN = '480317'


class Request:
  def __init__(self, app, value, remote='192.168.43.20'):
    self.app, self.value, self.remote = app, value, remote

  async def json(self):
    return self.value


@pytest.fixture
def device(tmp_path, monkeypatch):
  monkeypatch.setattr(body_control, 'ROOT', tmp_path / 'control')
  monkeypatch.setattr(body, 'require_own_page', lambda request: None)
  monkeypatch.setattr(body, 'unavailable', lambda params: d.why)
  network = []

  async def refusal(request):
    return network[0] if network else None
  monkeypatch.setattr(body.remote_move, 'refusal', refusal)
  monkeypatch.setattr(body.time, 'monotonic', lambda: d.now)
  pins = PinStore(tmp_path)
  d = NS(why=None, network=network, pins=pins, now=50., asked=[], app=None)
  d.app = {'params': None, 'body_keys': body.Keys(pins, lambda: d.now)}
  real = asyncio.sleep

  async def sleep(seconds):  # the car's process answers
    asked = json.loads((tmp_path / 'control' / 'request.json').read_text())
    d.asked.append(asked['action'])
    (tmp_path / 'control' / 'state.json').write_text(json.dumps({'stamp': d.now, 'request': asked['stamp'], 'running': True, 'action': asked['action']}))
    await real(0)
  monkeypatch.setattr(body.asyncio, 'sleep', sleep)

  def ask(action, remote='192.168.43.20', **more):
    response = asyncio.run(body.api_ask(Request(d.app, {'action': action, **more}, remote)))
    return response.status, json.loads(response.body)
  d.ask = ask
  return d


def test_locking_needs_no_pin_the_other_two_do(device):
  device.pins.set(PIN)
  assert device.ask('lock')[0] == 200
  for action in ('unlock', 'tailgate'):
    assert device.ask(action) == (403, {'ok': False, 'error': 'pin'})
  assert device.asked == ['lock']
  status, value = device.ask('unlock', pin=PIN)
  assert status == 200 and device.asked == ['lock', 'unlock']
  assert device.ask('tailgate', key=value['key'])[0] == 200


def test_the_right_ends_after_ten_minutes_with_another_pin_and_on_another_phone(device):
  device.pins.set(PIN)
  key = device.ask('unlock', pin=PIN)[1]['key']
  assert device.ask('unlock', remote='192.168.43.21', key=key)[1]['error'] == 'pin'
  device.now += 601
  assert device.ask('unlock', key=key)[1]['error'] == 'pin'
  key = device.ask('unlock', pin=PIN)[1]['key']
  device.pins.set('705294')
  assert device.ask('unlock', key=key)[1]['error'] == 'pin'
  device.pins.remove()
  assert device.ask('unlock', key=key)[1]['error'] == 'pin'
  assert device.ask('unlock', pin=PIN)[1]['error'] == 'pin_none'


def test_wrong_tries_are_counted_and_then_it_is_blocked(device):
  device.pins.set(PIN)
  left = device.pins.left()
  said = [device.ask('unlock', pin='999999')[1]['error'] for _ in range(left)]
  assert said == ['pin_wrong'] * (left - 1) + ['pin_blocked']
  assert device.ask('unlock', pin=PIN)[1]['error'] == 'pin_blocked' and device.asked == []
  for pin in (None, 5, [], {}):
    assert device.ask('unlock', pin=pin)[1]['error'] == 'pin_blocked'


def test_nothing_over_the_internet_or_without_an_answer_of_the_car(device):
  device.pins.set(PIN)
  for why in ('no_answer', 'not_asked', 'off', 'offroad', 'restart', 'car'):
    device.why = why
    assert device.ask('unlock', pin=PIN)[1]['error'] == why
  device.why = None
  for why in ('network', 'password'):
    device.network[:] = [why]
    assert device.ask('lock') == (403, {'ok': False, 'error': why})
  assert device.ask('horn')[0] == 400 and device.asked == []


def test_an_old_state_is_told_as_old(tmp_path):
  file = tmp_path / 'state.json'
  assert body.state(100., file) is None
  file.write_text(json.dumps({'stamp': 90., 'car': 'KIA_EV6', 'locked': False, 'tailgate': 'closed', 'mirrors': 'open', 'doors': {}}))
  assert body.state(91., file)['fresh'] is True
  assert body.state(190., file) | {'doors': 0} == {'locked': False, 'tailgate': 'closed', 'mirrors': 'open', 'doors': 0, 'fresh': False, 'age': 100}
  assert body_state.FILE.name == 'carrot-body-state.json'
