from types import SimpleNamespace

import pytest

from openpilot.common import vehicle_settings as store
from openpilot.selfdrive.carrot.server.features import vehicle_settings as feature
from openpilot.selfdrive.carrot.server.features.intro.reconfigure import SetupError

EV6 = frozenset((0x100 + i, 32) for i in range(120))
RAV4 = frozenset((0x20 + i, 8) for i in range(100))


@pytest.fixture
def api(monkeypatch, tmp_path):
  monkeypatch.setattr(store, 'PATH', str(tmp_path / 'vehicles.json'))
  monkeypatch.setattr(store, 'BASIC_BACKUP', str(tmp_path / 'basic.json'))
  values = {'CruiseSpeed1': 40}
  params = SimpleNamespace(values=values, get=values.get, put=values.__setitem__, remove=lambda key: values.pop(key, None), get_default_value=lambda key: None,
                           car=(EV6, 'KIA_EV6', ''), parked=True, off=True, get_bool=lambda key: params.off == (key == 'IsOffroad'))
  monkeypatch.setattr(store, 'present_car', lambda p: p.car)

  def guard(offroad_only=True):
    if not params.parked or offroad_only and not params.off:
      raise SetupError('park_required')
  params.listing = lambda: feature.listing(params, lambda: guard(offroad_only=False))
  params.change = lambda **body: feature.write(params, body, guard, None)
  return params


def error(api, code, **body):
  with pytest.raises(SetupError) as caught:
    api.change(**body)
  assert caught.value.code == code


def test_save_change_and_load(api):
  assert store.summary(api)['present'] == {'platform': 'KIA_EV6', 'saved': False}
  api.change(action='save', name='  My   EV6 ')
  shown = store.summary(api)
  first = shown['vehicles'][0]
  assert (first['name'], shown['active'], shown['present']['saved']) == ('My EV6', first['id'], True)
  assert set(first) == {'id', 'name', 'platform', 'new', 'used'}  # neither the VIN mark nor the messages leave the device
  error(api, 'already_saved', action='save', name='again')

  api.car = (RAV4, 'TOYOTA_RAV4_TSS2', '')
  api.values['CruiseSpeed1'] = 60
  api.change(action='save', name='RAV4')
  api.change(action='load', id=first['id'])
  assert api.values['CruiseSpeed1'] == 40 and store.summary(api)['active'] == first['id']


def test_rename_remove_and_switch_off(api):
  api.change(action='save', name='EV6')
  ident = store.summary(api)['active']
  state = store.read()
  state['vehicles'][0]['new'] = True
  store.write(state)
  api.change(action='rename', id=ident, name='Family car')
  assert store.summary(api)['vehicles'][0]['name'] == 'Family car' and not store.summary(api)['vehicles'][0]['new']
  api.change(action='auto', on=False)
  assert store.summary(api)['auto'] is False
  api.change(action='remove', id=ident)
  assert store.summary(api)['vehicles'] == [] and store.summary(api)['active'] is None and api.values['CruiseSpeed1'] == 40


def test_rejected_requests_change_nothing(api):
  error(api, 'invalid_selection', action='delete', id='1')
  error(api, 'invalid_selection', action='load', id='1', name='x')
  error(api, 'invalid_selection', action='auto', on=1)
  error(api, 'name_required', action='save', name='   ')
  error(api, 'vehicle_missing', action='load', id='none')
  api.car = None
  error(api, 'vehicle_unavailable', action='save', name='EV6')
  api.car, api.parked = (EV6, 'KIA_EV6', ''), False
  error(api, 'park_required', action='save', name='EV6')
  assert store.read()['vehicles'] == []


def test_managed_in_p_but_another_car_only_with_the_ignition_off(api):
  api.off = False
  api.change(action='save', name='EV6')
  first = store.summary(api)['active']
  api.car = (RAV4, 'TOYOTA_RAV4_TSS2', '')
  api.change(action='save', name='RAV4')
  api.change(action='rename', id=first, name='Family car')
  api.change(action='auto', on=False)
  error(api, 'park_required', action='load', id=first)
  shown = api.listing()
  assert (shown['offroad'], shown['manage'], shown['active'] != first) == (False, True, True)
  api.change(action='remove', id=first)
  assert [v['name'] for v in store.summary(api)['vehicles']] == ['RAV4']
  api.parked = False
  assert api.listing()['manage'] is False
  error(api, 'park_required', action='rename', id=first, name='x')


def test_the_request_guard_really_differs_for_loading(monkeypatch):
  """Through apply_change, with the shared guard replaced."""
  import asyncio
  import json
  from openpilot.selfdrive.carrot.server.features import vehicle
  from openpilot.selfdrive.carrot.server.services import params
  asked = []
  monkeypatch.setattr(vehicle, '_reconfigure_guard', lambda app, offroad_only=False: asked.append(offroad_only))
  monkeypatch.setattr(params, 'HAS_PARAMS', True)
  monkeypatch.setattr(params, 'Params', lambda: None)
  monkeypatch.setattr(store, 'act', lambda *a, **k: None)
  for body in ({'action': 'remove', 'id': 'a'}, {'action': 'load', 'id': 'a'}):
    async def read(body=body):
      return body
    request = SimpleNamespace(headers={}, host='c4', content_type='application/json', content_length=20, json=read, app=None)
    assert json.loads(asyncio.run(feature.api_change(request)).text)['ok']
  assert asked == [False, True]
  asked.clear()
  request.json = lambda: asyncio.sleep(0, {'CanfdHDA2': 9})
  asyncio.run(vehicle.apply_change(request, lambda p, body, guard, record: guard()))
  assert asked == [True]  # the harness still needs the ignition off
