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
                           car=(EV6, 'KIA_EV6', ''), parked=True)
  monkeypatch.setattr(feature, 'present_car', lambda p: p.car)

  def guard():
    if not params.parked:
      raise SetupError('park_required')
  params.change = lambda **body: feature.write(params, body, guard, None)
  return params


def error(api, code, **body):
  with pytest.raises(SetupError) as caught:
    api.change(**body)
  assert caught.value.code == code


def test_save_change_and_load(api):
  assert feature.summary(api)['present'] == {'platform': 'KIA_EV6', 'saved': False}
  api.change(action='save', name='  My   EV6 ')
  shown = feature.summary(api)
  first = shown['vehicles'][0]
  assert (first['name'], shown['active'], shown['present']['saved']) == ('My EV6', first['id'], True)
  assert set(first) == {'id', 'name', 'platform', 'new', 'used'}  # neither the VIN mark nor the messages leave the device
  error(api, 'already_saved', action='save', name='again')

  api.car = (RAV4, 'TOYOTA_RAV4_TSS2', '')
  api.values['CruiseSpeed1'] = 60
  api.change(action='save', name='RAV4')
  api.change(action='load', id=first['id'])
  assert api.values['CruiseSpeed1'] == 40 and feature.summary(api)['active'] == first['id']


def test_rename_remove_and_switch_off(api):
  api.change(action='save', name='EV6')
  ident = feature.summary(api)['active']
  state = store.read()
  state['vehicles'][0]['new'] = True
  store.write(state)
  api.change(action='rename', id=ident, name='Family car')
  assert feature.summary(api)['vehicles'][0]['name'] == 'Family car' and not feature.summary(api)['vehicles'][0]['new']
  api.change(action='auto', on=False)
  assert feature.summary(api)['auto'] is False
  api.change(action='remove', id=ident)
  assert feature.summary(api)['vehicles'] == [] and feature.summary(api)['active'] is None and api.values['CruiseSpeed1'] == 40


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
