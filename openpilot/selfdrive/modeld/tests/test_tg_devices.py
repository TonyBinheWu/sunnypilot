"""A damaged tg_input_devices.json must not stop the models."""
import ast
import json
import os
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.modeld import helpers, tg_devices

MODELD, DM = 'openpilot.selfdrive.modeld.modeld', 'openpilot.selfdrive.modeld.dmonitoringmodeld'


@pytest.mark.parametrize('text', ['', '{', '[]', '{}', 'null', '\0\0\0', None])
def test_a_damaged_or_missing_file_gives_the_defaults(tmp_path, monkeypatch, text):
  path = tmp_path / 'tg.json'
  if text is not None:
    path.write_text(text)
  monkeypatch.setattr(helpers, 'TG_INPUT_DEVICES_PATH', path)
  monkeypatch.delenv('DEV', raising=False)
  assert tg_devices.get_tg_input_devices(DM, False) == {'DEV': 'QCOM'}
  assert tg_devices.get_tg_input_devices(MODELD, False) == {'WARP_DEV': 'QCOM', 'QUEUE_DEV': 'QCOM'}
  assert tg_devices.get_tg_input_devices(MODELD, True) == {'WARP_DEV': 'QCOM', 'QUEUE_DEV': 'AMD'}


def test_a_good_file_is_used(tmp_path, monkeypatch):
  path = tmp_path / 'tg.json'
  path.write_text(json.dumps({DM: {'default': {'DEV': 'CPU'}}}))
  monkeypatch.setattr(helpers, 'TG_INPUT_DEVICES_PATH', path)
  assert tg_devices.get_tg_input_devices(DM, False) == {'DEV': 'CPU'}


def test_the_build_writes_the_file_in_one_step(tmp_path, monkeypatch):
  source = Path(helpers.__file__).with_name('SConscript').read_text(encoding='utf-8')
  tree = ast.parse(source)
  function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'write_tg_devices')
  scope = {'json': json, 'os': os, 'tg_devices': {DM: {'default': {'DEV': 'QCOM'}}}}
  exec(compile(ast.Module(body=[function], type_ignores=[]), 'SConscript', 'exec'), scope)
  target = tmp_path / 'tg.json'
  target.write_text('old')
  replaced = []
  replace = os.replace
  def seen(a, b):
    replaced.append((Path(b).read_text(), json.loads(Path(a).read_text())))
    replace(a, b)
  monkeypatch.setattr(os, 'replace', seen)
  scope['write_tg_devices']([str(target)], None, NS())
  assert replaced == [('old', scope['tg_devices'])] and json.loads(target.read_text()) == scope['tg_devices']
  assert [p.name for p in tmp_path.iterdir()] == ['tg.json']
