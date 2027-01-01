import asyncio
import json
import time
from types import SimpleNamespace as NS

import pytest
from aiohttp import web

from openpilot.cereal import car
from opendbc.car.hyundai.values import HyundaiSafetyFlags
from openpilot.selfdrive.carrot.server.features import park_steer as api


class Params(dict):
  def get_bool(self, key):
    return bool(self.get(key))

  def get_int(self, key):
    return int(self.get(key) or 0)


def params(fingerprint='KIA_EV6', flag=True, **values):
  cp = car.CarParams.new_message(carFingerprint=fingerprint)
  cp.init('safetyConfigs', 1)
  cp.safetyConfigs[0].safetyParam = int(HyundaiSafetyFlags.CANFD_PARK_STEER) if flag else 0
  return Params(CarParams=cp.to_bytes(), **{'CanfdParkSteer': 1, 'CanfdBlinkerKick': 1, 'CanfdBlinkerKickMode': 1, **values})


def request(p, body=None, origin='http://c4', path='/api/parking/steer-test'):
  async def read():
    return body
  return NS(app={'params': p}, json=read, headers={'Origin': origin}, host='c4', scheme='http', content_type='application/json', path=path)


@pytest.mark.parametrize('kw,why', [({}, None), ({'fingerprint': 'HYUNDAI_IONIQ_5'}, 'car'),
                                    ({'CanfdParkSteer': 0}, 'off'), ({'CanfdBlinkerKick': 0}, 'piggyback'),
                                    ({'CanfdBlinkerKickMode': 0}, 'piggyback'), ({'IsOffroad': 1}, 'offroad'), ({'flag': False}, 'restart')])
def test_why_there_is_no_test(monkeypatch, tmp_path, kw, why):
  monkeypatch.setattr(api, 'ROOT', tmp_path)
  p = params(**kw)
  assert json.loads(asyncio.run(api.api_state(request(p))).text) == {'ok': True, 'unavailable': why, 'last': None}
  if why:
    answer = asyncio.run(api.api_ask(request(p, {'action': 'start'})))
    assert answer.status == 409 and not (tmp_path / 'request.json').exists()


def test_it_waits_for_the_answer_of_the_car(monkeypatch, tmp_path):
  monkeypatch.setattr(api, 'ROOT', tmp_path)

  async def run():
    task = asyncio.create_task(api.api_ask(request(params(), {'action': 'start'})))
    await asyncio.sleep(.02)
    asked = json.loads((tmp_path / 'request.json').read_text())
    (tmp_path / 'state.json').write_text(json.dumps({'stamp': time.monotonic(), 'request': asked['stamp'], 'running': True, 'phase': 'ask'}))
    return asked, await task
  asked, answer = asyncio.run(run())
  assert asked['action'] == 'start' and answer.status == 200 and json.loads(answer.text)['last']['running']
  (tmp_path / 'state.json').unlink()
  assert asyncio.run(api.api_ask(request(params(), {'action': 'start'}))).status == 503


def test_only_the_cockpits_own_page_and_known_actions(monkeypatch, tmp_path):
  monkeypatch.setattr(api, 'ROOT', tmp_path)
  with pytest.raises(web.HTTPForbidden):
    asyncio.run(api.api_ask(request(params(), {'action': 'start'}, origin='http://elsewhere')))
  for bad in ({}, [], {'action': 'steer'}):
    assert asyncio.run(api.api_ask(request(params(), bad))).status == 400


def test_the_hold_test_has_its_own_folder(monkeypatch, tmp_path):
  monkeypatch.setattr(api, 'ROOT', tmp_path / 'steer')
  monkeypatch.setattr(api.park_hold, 'ROOT', tmp_path / 'hold')
  asked = request(params(), {'action': 'start'}, path='/api/parking/hold-test')
  assert asyncio.run(api.api_ask(asked)).status == 503  # nobody answers here
  assert (tmp_path / 'hold/request.json').exists() and not (tmp_path / 'steer').exists()
  (tmp_path / 'hold/state.json').write_text(json.dumps({'stamp': time.monotonic(), 'running': False, 'reason': 'done'}))
  assert json.loads(asyncio.run(api.api_state(asked)).text)['last']['reason'] == 'done'
  assert json.loads(asyncio.run(api.api_state(request(params()))).text)['last'] is None
