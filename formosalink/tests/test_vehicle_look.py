import json
from types import SimpleNamespace

import pytest

from openpilot.sunnypilot.formosalink.vehicle_look import vehicle_look


@pytest.mark.parametrize('name,settings,expected', [
  ('KIA_SORENTO_2024', {}, {'car_model': 'sorento', 'car_color': None}),
  (b'KIA_EV6', {'vision_vehicle_model': 'auto', 'vision_vehicle_color': 'red'}, {'car_model': 'ev6', 'car_color': '#a72d39'}),
  ('KIA_EV6', {'vision_vehicle_model': 'ev9', 'vision_vehicle_color': '#0A0B0C'}, {'car_model': 'ev9', 'car_color': '#0a0b0c'}),
  ('TOYOTA_RAV4', {'vision_vehicle_color': '<b>'}, {'car_model': None, 'car_color': None}),
  (None, {'vision_vehicle_model': ['x']}, {'car_model': None, 'car_color': None}),
  ('KIA_EV6', {'vision_vehicle_wrap': 'camo/matte/#4f6152/#c8c6b0/-/-/50'}, {'car_model': 'ev6', 'car_color': None, 'car_wrap': 'camo/matte/#4f6152/#c8c6b0/-/-/50'}),
  ('KIA_EV6', {'vision_vehicle_wrap': '<b>'}, {'car_model': 'ev6', 'car_color': None}),
  ('KIA_EV6', [], {'car_model': 'ev6', 'car_color': None}),
])
def test_only_known_models_and_colors_leave_the_device(tmp_path, name, settings, expected):
  path = tmp_path / 'web.json'
  path.write_text(json.dumps(settings))
  assert vehicle_look(SimpleNamespace(get=lambda key: name), path) == {'car_wrap': '', **expected}


def test_missing_or_broken_settings(tmp_path):
  params = SimpleNamespace(get=lambda key: 'KIA_EV9')
  assert vehicle_look(params, tmp_path / 'none')['car_model'] == 'ev9'
  (tmp_path / 'bad').write_text('{')
  assert vehicle_look(params, tmp_path / 'bad')['car_model'] == 'ev9'
