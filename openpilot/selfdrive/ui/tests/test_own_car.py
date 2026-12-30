import json
from pathlib import Path
import re

import numpy as np
import pytest

from opendbc.car.hyundai.values import CAR
from openpilot.selfdrive.ui.own_car import KNOWN, MODELS, PAINTS, own_car, own_paint

SELFDRIVE = Path(__file__).resolve().parents[2]
FILES = SELFDRIVE / 'assets/vehicle_models/own'
WEB = SELFDRIVE / 'carrot/web'


@pytest.mark.parametrize('fingerprint,model', [
  ('KIA_EV6', 'ev6'), ('KIA_EV6_PE', 'ev6'), ('KIA_EV9', 'ev9'), ('KIA_SORENTO_2024', 'sorento'), ('KIA_SORENTO_4TH_GEN', 'sorento2022'),
  ('KIA_SORENTO_HEV_4TH_GEN', 'sorento2022'), ('HYUNDAI_IONIQ_5', 'ioniq5'), ('HYUNDAI_IONIQ_5_N', 'ioniq5n'), ('HYUNDAI_CUSTIN_1ST_GEN', 'custin'),
  ('HYUNDAI_SANTAFE_MX5', 'santafe'), ('HYUNDAI_TUCSON_4TH_GEN', 'tucson'), ('KIA_CARNIVAL_4TH_GEN', 'carnival'), ('TOYOTA_RAV4', None), ('', None), (None, None)])
def test_the_detected_car_has_its_model(fingerprint, model):
  assert own_car(fingerprint) == model


def test_the_choice_comes_first():
  assert own_car('KIA_EV6', 'ev9') == 'ev9' and own_car('TOYOTA_RAV4', 'kona') == 'kona'
  assert own_car('KIA_EV6', 'niro') is None and own_car('KIA_EV6', '../x') is None  # no model of these


def test_the_color_of_the_cockpit():
  source = (WEB / 'src/features/cockpit/vehicle_paint.js').read_text(encoding='utf-8')
  assert {name: int(value, 16) for name, value in re.findall(r"\b(white|silver|gray|black|red|blue|green|beige|orange):'#(\w{6})'", source)} == PAINTS
  assert own_paint('#138786') == 0x138786 and own_paint('blue') == 0x355D8B
  assert own_paint(None) is own_paint('') is own_paint('#12') is own_paint('url(x)') is None


def test_same_cars_as_the_cockpit():
  assert MODELS == set(json.loads((WEB / 'assets/showroom/catalog.json').read_text(encoding='utf-8')))
  source = (WEB / 'src/features/cockpit/vehicle.js').read_text(encoding='utf-8')
  rules = [(re.compile(p.replace('?:', '')) if p else None, inside, model) for p, inside, model in
           re.findall(r"if\((?:/([^/]+)/\.test\(compact\)|compact\.includes\('(\w+)'\)[^)]*?)\)id='(\w+)'", source)]
  for car in CAR:
    name = re.sub('[^A-Z0-9]', '', str(car).upper())
    found = next((model for pattern, inside, model in rules if (pattern.search(name) if pattern else inside in name)), None)
    assert own_car(str(car)) == (found if found in MODELS else None) or own_car(str(car)) == 'ioniq5n', car


@pytest.mark.parametrize('name', sorted({model for _, model in KNOWN}))
def test_meshes_are_whole_and_small_enough(name):
  with np.load(FILES / f'{name}.npz') as data:
    where, index, size = data['where'] * float(data['unit']), data['index'], data['size']
    assert len(where) == len(data['normal']) == len(data['color']) < 65536 and len(index) % 3 == 0 and index.max() < len(where)
    assert 5000 < len(index) // 3 <= 30000
    codes = set(data['color'][:, 3].tolist())
  assert {0, 240, 250} <= codes <= {0, 235, 240, 245, 250, 255}  # paint, glass and tail lamps are there
  assert 3.4 < size[2] < 5.5 and 1.5 < size[0] < 2.3 and 1.4 < size[1] < 2.4
  assert abs(where[:, 1].min()) < .02 and np.abs(where[:, 2].min() + where[:, 2].max()) < .05
