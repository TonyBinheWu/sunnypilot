import json
from pathlib import Path
import re

import pytest

from openpilot.common import vehicle_settings as v
from openpilot.common.params import Params, UnknownKeyName

EV6 = frozenset((0x100 + i, 32) for i in range(200))
EV6_RADAR = EV6 | frozenset((0x500 + i, 24) for i in range(32))
SORENTO = frozenset((0x100 + i, 32) for i in range(120, 330))
RAV4 = frozenset((0x20 + i, 8) for i in range(160))
VIN, TWIN = 'KNAC381AFP5000001', 'KNAC381AFP5000002'


def car(ident, seen, platform='', vin=''):
  return {'id': ident, 'platform': platform, 'vin': v.vin_mark(vin), 'messages': [list(m) for m in seen]}


@pytest.mark.parametrize('seen,vin,platform,result', [
  (EV6, '', None, ('ev6', False)), (EV6_RADAR, '', None, ('ev6', False)),            # another radar mode is the same car
  (RAV4, '', None, ('rav4', False)), (SORENTO, '', None, (None, True)),               # a third car
  (frozenset(list(EV6)[:30]), '', None, (None, False)),                              # the car is only waking up
  (frozenset(sorted(EV6)[:90]), '', None, (None, False)), (frozenset(), '', None, (None, False)),
  (frozenset(sorted(EV6)[:160]) | frozenset(sorted(SORENTO)[-40:]), '', None, (None, False)),  # neither clearly this nor another one
  (RAV4, '', 'TOYOTA_RAV4_TSS2', ('rav4', False)), (EV6, '', 'KIA_EV9', (None, True))])
def test_recognizing_a_vehicle(seen, vin, platform, result):
  vehicles = [car('ev6', EV6, 'KIA_EV6'), car('rav4', RAV4, 'TOYOTA_RAV4_TSS2')]
  assert v.recognize(vehicles, 'ev6', seen, vin, platform) == result


def test_two_cars_of_the_same_model_need_the_vin():
  vehicles = [car('mine', EV6, 'KIA_EV6', VIN), car('yours', EV6, 'KIA_EV6', TWIN)]
  assert v.recognize(vehicles, 'mine', EV6, TWIN, None) == ('yours', False)
  assert v.recognize(vehicles, 'mine', EV6, '', None) == ('mine', False)   # not readable: keep the present settings
  assert v.recognize(vehicles, None, EV6, '', None) == (None, False)
  assert v.recognize(vehicles[:1], 'mine', EV6, TWIN, None) == (None, True)  # the same model, but not this car
  assert v.vin_mark('0' * 17) == v.vin_mark(None) == '' and VIN not in v.vin_mark(VIN)


def test_messages_ignore_the_bus_and_diagnostics():
  assert v.messages({0: {0x100: 8, 0x7E8: 8}, 5: {0x101: 24, 0x18DA0000: 8}}) == {(0x100, 8), (0x101, 24)}
  assert v.saved_messages("{0: {256: 8}}") == {(0x100, 8)}
  assert v.saved_messages('broken(') == v.saved_messages(None) == v.saved_messages('[1]') == frozenset()


@pytest.fixture
def params():
  params = Params()
  for key in v.KEYS:
    try:
      default = params.get_default_value(key)
    except UnknownKeyName:  # built before this key
      continue
    params.remove(key) if default is None else params.put(key, default)
  return params


@pytest.fixture
def path(tmp_path, monkeypatch):
  monkeypatch.setattr(v, 'BASIC_BACKUP', str(tmp_path / 'basic.json'))
  return str(tmp_path / 'state' / 'vehicles.json')


def buses(seen):
  return {0: dict(sorted(seen))}


def saved(params, path, *cars):
  state = v.read(path)
  for name, seen, values in cars:
    v.add(params, state, name, seen, values=values)
  state['active'] = state['vehicles'][0]['id']
  v.write(state, path)
  return [x['id'] for x in state['vehicles']]


def test_every_key_exists_and_nothing_of_the_device_is_touched():
  registry = dict(re.findall(r'\{"(\w+)", *\{([^}]*)\}', Path(v.__file__).with_name('params_keys.h').read_text(encoding='utf-8')))
  assert len(set(v.KEYS)) == len(v.KEYS) and all('PERSISTENT' in registry.get(key, '') for key in v.KEYS)
  assert not {'LanguageSetting', 'DriverMonitoringEnabled', 'DisableDM', 'ShareData', 'SshEnabled', 'DongleId', 'OpenpilotEnabledToggle'} & set(v.KEYS)


def test_nothing_happens_before_a_vehicle_is_saved(params, path):
  params.put('CruiseSpeed1', 77)
  assert not v.StartOfDrive(params, path).seen(buses(EV6), '', None)
  assert params.get('CruiseSpeed1') == 77 and v.read(path)['vehicles'] == []


def test_changes_made_on_the_road_stay_with_their_car(params, path):
  ev6, rav4 = saved(params, path, ('EV6', EV6, {'CruiseSpeed1': 40, 'CarSelected3': 'Kia EV6 (with HDA II) 2022-24'}), ('RAV4', RAV4, {'CruiseSpeed1': 60}))
  params.put('CruiseSpeed1', 45)
  params.put('CarSelected3', 'Kia EV6 (with HDA II) 2022-24')
  assert not v.StartOfDrive(params, path).seen(buses(EV6), '', None)  # still the same car

  assert v.StartOfDrive(params, path).seen(buses(RAV4), '', None)
  assert params.get('CruiseSpeed1') == 60 and params.get('CarSelected3') == params.get_default_value('CarSelected3')
  params.put('CruiseSpeed1', 65)
  assert v.StartOfDrive(params, path).seen(buses(EV6), '', None)
  assert params.get('CruiseSpeed1') == 45 and params.get('CarSelected3').startswith('Kia EV6')
  state = v.read(path)
  assert state['active'] == ev6 and v.find(state, rav4)['values']['CruiseSpeed1'] == 65


def test_a_new_car_starts_with_the_defaults_and_is_kept_for_a_decision(params, path):
  saved(params, path, ('EV6', EV6, {}))
  params.put('CustomSteerMax', 384)
  start = v.StartOfDrive(params, path)
  assert start.seen(buses(RAV4), '', None)
  start.known('TOYOTA_RAV4_TSS2', VIN)
  state = v.read(path)
  new = v.find(state, state['active'])
  assert params.get('CustomSteerMax') == params.get_default_value('CustomSteerMax')
  assert (new['name'], new['platform'], new['new'], new['vin']) == ('TOYOTA_RAV4_TSS2', 'TOYOTA_RAV4_TSS2', True, v.vin_mark(VIN))
  assert state['vehicles'][0]['values']['CustomSteerMax'] == 384


def test_an_interrupted_change_is_finished_and_not_saved_as_settings(params, path, monkeypatch):
  ev6, rav4 = saved(params, path, ('EV6', EV6, {'CruiseSpeed1': 40}), ('RAV4', RAV4, {'CruiseSpeed1': 60, 'CruiseSpeed2': 80}))
  params.put('CruiseSpeed1', 41)

  def power_lost(params, values):
    params.put('CruiseSpeed1', values['CruiseSpeed1'])
    raise KeyboardInterrupt
  with monkeypatch.context() as m:
    m.setattr(v, 'put_values', power_lost)
    with pytest.raises(KeyboardInterrupt):
      v.StartOfDrive(params, path).seen(buses(RAV4), '', None)
  state = v.read(path)
  assert state['active'] == ev6 and state['switching'] == rav4 and v.find(state, ev6)['values']['CruiseSpeed1'] == 41
  assert v.StartOfDrive(params, path).seen(buses(RAV4), '', None)
  state = v.read(path)
  assert state['active'] == rav4 and state['switching'] is None and params.get('CruiseSpeed2') == 80
  assert v.find(state, ev6)['values']['CruiseSpeed1'] == 41


def test_switched_off_unclear_and_damaged_change_nothing(params, path, tmp_path):
  saved(params, path, ('EV6', EV6, {}), ('RAV4', RAV4, {'CruiseSpeed1': 60}))
  before = v.snapshot(params)
  assert not v.StartOfDrive(params, path).seen(buses(list(RAV4)[:20]), '', None)
  state = v.read(path)
  state['auto'] = False
  v.write(state, path)
  assert not v.StartOfDrive(params, path).seen(buses(RAV4), '', None)
  with open(path, 'w') as f:
    f.write('{broken')
  assert not v.StartOfDrive(params, path).seen(buses(RAV4), '', None)
  assert v.snapshot(params) == before


def test_settings_unknown_to_a_file_take_their_default(params, path):
  _, rav4 = saved(params, path, ('EV6', EV6, {}), ('RAV4', RAV4, {'CruiseSpeed1': 60, 'SshEnabled': True}))
  assert 'SshEnabled' not in v.find(v.read(path), rav4)['values']
  params.put('TFollowGap1', 150)
  v.switch(params, v.read(path), rav4, path)
  assert params.get('TFollowGap1') == params.get_default_value('TFollowGap1')
  assert json.load(open(path))['active'] == rav4


def test_limit_and_missing_vehicle(params, path):
  state = v.read(path)
  for i in range(v.MAX_VEHICLES):
    v.add(params, state, f'{i}', EV6)
  with pytest.raises(v.VehicleSettingsError, match='vehicle_limit'):
    v.add(params, state, 'more', EV6)
  with pytest.raises(v.VehicleSettingsError, match='vehicle_missing'):
    v.switch(params, state, 'none', path)


def test_the_change_is_announced_for_a_moment(params, path):
  saved(params, path, ('EV6', EV6, {}), ('Family car', RAV4, {}))
  assert v.just_changed(path) is None
  assert v.StartOfDrive(params, path).seen(buses(RAV4), '', None)
  assert v.just_changed(path) == ('Family car', False)
  assert v.just_changed(path, now=v.read(path)['changed'] + 46) is None
  assert v.just_changed(path, now=1.) is None  # the time of an earlier boot
