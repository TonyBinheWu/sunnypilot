import importlib
from pathlib import Path
import sys
import types

import pytest

from openpilot.common.recommended_settings import DISPLAY_DEFAULTS, fill_missing

package = types.ModuleType('_recommended_tests')
package.__path__ = [str(Path(__file__).resolve().parents[1] / 'features/intro')]
sys.modules[package.__name__] = package
profile = importlib.import_module(package.__name__ + '.recommended')


class Params(dict):
  defaults = {**dict.fromkeys(DISPLAY_DEFAULTS, 1), 'DeviceSceneDim': False, 'OpenpilotEnabledToggle': True,
              'SunnyCruisePlanner': 0, 'DynamicExperimentalControl': False, 'CruiseSpeedUnitBasic': 1,
              'CarParamsPersistent': None, 'CarSelected3': None, 'CanfdHDA2': 2, 'NNFF': 0, 'Secret': None}

  def all_keys(self):
    return [name.encode() for name in self.defaults]

  def get_default_value(self, key):
    return self.defaults[key.decode()]

  def get(self, key):
    return super().get(key.decode() if isinstance(key, bytes) else key)

  def get_bool(self, key):
    return bool(self.get(key))

  def put(self, key, value):
    name = key.decode() if isinstance(key, bytes) else key
    assert type(value) is type(self.defaults[name])
    self[name] = value


def test_update_only_fills_missing_display_preferences():
  p = Params(CanfdHDA2=0, ShowRadarInfo=0, DeviceSceneDim=False, SunnyCruisePlanner=1, OpenpilotEnabledToggle=False)
  before = p.copy()
  fill_missing(p)
  assert p == {**{k: v for k, v in p.defaults.items() if v is not None}, **DISPLAY_DEFAULTS, **before}
  p['ShowLaneInfo'] = -1
  before = p.copy()
  fill_missing(p)
  assert p == before


@pytest.fixture
def device(monkeypatch):
  p = Params(Secret='private', CarSelected3='vehicle', CarParamsPersistent=b'long', CanfdHDA2=1)
  fill_missing(p)
  monkeypatch.setattr(profile, 'supported_longitudinal', lambda raw: raw == b'long')
  return p


def submit(p, changes, guard=lambda: None, records=None):
  body = {'revision': profile.preview(p)['revision'], 'changes': changes}
  return profile.apply(p, body, guard, lambda *row: records.append(row) if records is not None else None)


def test_preview_and_apply_with_capability_and_no_activation(device):
  state = profile.preview(device)
  assert set(state['targets']) == set(profile.OPTIONS) - {'Ev6AngleServo', 'SteerSpeedBands', 'KiaTurnInAssist', 'LaneLineCheck'}  # not a known car
  assert set(state['values']).isdisjoint(('Secret', 'CarSelected3', 'CarParamsPersistent', 'CanfdHDA2'))
  records = []
  result = submit(device, state['targets'], records=records)
  assert result['applied'] == {'SunnyCruisePlanner': 2, 'DynamicExperimentalControl': True, 'CruiseSpeedUnitBasic': 10}
  assert {r[0] for r in records} == set(result['applied'])
  assert device['CanfdHDA2'] == 1 and device['NNFF'] == 0 and 'ExperimentalMode' not in device
  assert not submit(device, state['targets'])['applied']


@pytest.mark.parametrize('raw,enabled', [(None, True), (b'stock', True), (b'long', False)])
def test_no_planner_changes_for_stock_or_unconfirmed(device, raw, enabled):
  device.update(CarParamsPersistent=raw, OpenpilotEnabledToggle=enabled)
  assert profile.preview(device)['targets'] == DISPLAY_DEFAULTS
  with pytest.raises(profile.SetupError, match='invalid_selection'):
    submit(device, {'SunnyCruisePlanner': 2})


@pytest.mark.parametrize('key,value', [('NNFF', 1), ('CanfdHDA2', 2), ('Secret', 0), ('AutoEngage', 2),
                                       ('ShowLaneInfo', 3), ('SunnyCruisePlanner', True), ('DynamicExperimentalControl', 1)])
def test_disallow_unreviewed_types_and_settings(device, key, value):
  before = device.copy()
  with pytest.raises(profile.SetupError, match='invalid_selection'):
    submit(device, {'ShowRadarInfo': 1, key: value})
  assert device == before


def test_guard_or_fingerprint_change_rolls_back(device):
  before = device.copy()
  def guard():
    if device['ShowRadarInfo'] == 1:
      raise profile.SetupError('park_required')
  with pytest.raises(profile.SetupError, match='park_required'):
    submit(device, {'ShowRadarInfo': 1, 'ShowLaneInfo': 0}, guard)
  assert device == before
  def swap():
    if device['ShowRadarInfo'] == 1:
      device['CarParamsPersistent'] = b'other'
  with pytest.raises(profile.SetupError, match='settings_changed'):
    submit(device, {'ShowRadarInfo': 1, 'ShowLaneInfo': 0}, swap)
  assert device == {**before, 'CarParamsPersistent': b'other'}


def test_stale_preview_and_failed_readback(device):
  revision = profile.preview(device)['revision']
  device['ShowLaneInfo'] = 1
  with pytest.raises(profile.SetupError, match='settings_changed'):
    profile.apply(device, {'revision': revision, 'changes': {'ShowLaneInfo': 2}}, lambda: None, print)
  device.put = lambda key, value: None
  with pytest.raises(profile.SetupError, match='write_failed'):
    submit(device, {'ShowLaneInfo': 2})
  assert device['ShowLaneInfo'] == 1


@pytest.mark.parametrize('language,lines,wanted', [
  ('zh-CHT', True, 3), ('main_zh-CHT', True, 3), ('zh-CHT', False, None), ('en', True, None), (None, True, None)])
def test_line_rules_of_taiwan_are_only_offered_there(device, monkeypatch, language, lines, wanted):
  monkeypatch.setitem(device.defaults, 'LaneLineCheck', 0)
  monkeypatch.setitem(device.defaults, 'LanguageSetting', 'en')
  monkeypatch.setattr(profile, 'tells_lines', lambda raw: lines)
  device['LaneLineCheck'] = 0
  if language:
    device['LanguageSetting'] = language
  state = profile.preview(device)
  assert state['targets'].get('LaneLineCheck') == wanted
  if wanted:
    submit(device, {'LaneLineCheck': 3})
    assert device['LaneLineCheck'] == 3
