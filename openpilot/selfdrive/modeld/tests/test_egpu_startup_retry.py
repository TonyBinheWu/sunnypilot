"""Exercise the production loader with failed and recovering device constructors."""
import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from openpilot.common import sunny_models
from openpilot.selfdrive.modeld import precompiled_runner
from openpilot.selfdrive.modeld.helpers import usbgpu_pcie_not_ready


@pytest.mark.parametrize('precompiled,failures,expected_calls', [(True, 10, 2), (True, 1, 2), (False, 10, 6)])
@pytest.mark.parametrize('message', ['PCIe link not up (LTSSM=0x00)', 'bulk OUT 0x02 failed: Input/Output Error'])
def test_link_retry_stops_then_preserves_internal_fallback(monkeypatch, tmp_path, precompiled, failures, expected_calls, message):
  source = Path(__file__).parents[1] / 'modeld.py'
  tree = ast.parse(source.read_text(encoding='utf8'))
  constants = [node for node in tree.body if isinstance(node, ast.Assign)
               and any(isinstance(t, ast.Name) and t.id.startswith('USBGPU_') for t in node.targets)]
  loader = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == 'load_usbgpu_model')
  # The enclosing modeld loop needs device services. Run its unmodified loader body
  # with closure storage represented by globals, plus the actual attempt selection.
  loader.body = [ast.copy_location(ast.Global(names=n.names), n) if isinstance(n, ast.Nonlocal) else n for n in loader.body]
  selection = next(n for n in ast.walk(tree) if isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == 'init_attempts' for t in n.targets))
  calls, queued, sleeps, refreshes = [], [], [], []
  sentinel = object()
  def construct(*args):
    calls.append(args)
    if len(calls) <= failures:
      raise RuntimeError(message)
    return sentinel
  monkeypatch.setattr(precompiled_runner, 'PrecompiledModelState', construct)
  namespace = {
    'sunny_models': sunny_models, 'load_reason': 'unknown',
    'sunny_big': None, 'precompiled': precompiled, 'usbgpu_model': None, 'usbgpu_pkl_path': tmp_path / 'model.pkl',
    'vipc_client_main': SimpleNamespace(width=1928, height=1208), 'ModelState': construct,
    'usbgpu_pcie_not_ready': usbgpu_pcie_not_ready, 'time': SimpleNamespace(sleep=sleeps.append),
    'refresh_usbgpu_device_cache': lambda: refreshes.append(True),
    'cloudlog': SimpleNamespace(warning=lambda *a: None, exception=lambda *a: None),
    'queue_usbgpu_error_tmux': lambda *a: queued.append(a), 'params': object(),
  }
  exec(compile(ast.fix_missing_locations(ast.Module(body=[*constants, selection, loader], type_ignores=[])), str(source), 'exec'), namespace)
  namespace['load_usbgpu_model']()
  assert len(calls) == expected_calls
  assert len(sleeps) == len(refreshes) == expected_calls - 1
  if failures < expected_calls:
    assert namespace['usbgpu_model'] is sentinel and not queued
  else:
    assert namespace['usbgpu_model'] is None and len(queued) == 1
    assert namespace['load_reason'] == ('pcie' if message.startswith('PCIe') else 'usb_bridge')


@pytest.mark.parametrize('broken', [None, 'load', 'warm', 'external', 'both', 'stock'])
def test_springbok_prepares_local_fallbacks_before_owner(broken):
  import threading
  import time
  from unittest.mock import Mock
  source = Path(__file__).parents[1] / 'modeld.py'
  text = source.read_text(encoding='utf8')
  start = text.index('  def prepare_selected_internal(')
  end = text.index('  # Keep the existing eGPU selection', start)
  # Execute the real setup, including the loader thread and fallback selection.
  body = 'def setup():\n' + text[start:end] + '  return model, small_model, stock_standby\n'
  order, flags = [], {}
  scarab, springbok = sunny_models.op10.SCARAB, sunny_models.op10.SPRINGBOK

  def load(w, h, key):
    order.append(('load', key))
    if (key == scarab and broken in ('load', 'both')) or (key == springbok and broken in ('external', 'both')):
      raise RuntimeError('test: model unavailable')
    return SimpleNamespace(key=key, close=lambda: order.append(('close', key)))

  def warm(model, camera):
    order.append(('warm', model.key))
    if (model.key == scarab and broken == 'warm') or (model.key == 'cd210' and broken == 'stock'):
      raise RuntimeError('standby warmup failed')

  config = SimpleNamespace(op10=sunny_models.op10, mark_load=Mock(), failure_code=sunny_models.failure_code,
                           requires_camera_pair=lambda key: True)
  scope = dict(USBGPU=True, sunny_big=springbok, sunny_small=scarab, sunny_models=config, SunnyModelState=load,
               ModelState=lambda w, h, big, enable_shadow: load(w, h, 'cd210'), warm_internal_model_from_camera=warm,
               time=time, threading=threading, cloudlog=Mock(), params=SimpleNamespace(put_bool=flags.__setitem__),
               vipc_client_main=SimpleNamespace(width=1344, height=760), main_wide_camera=False, use_extra_client=True,
               USBGPU_MODEL_LOAD_TIMEOUT=2, USBGPU_INIT_ATTEMPTS=1, usbgpu_pcie_not_ready=usbgpu_pcie_not_ready,
               st=time.monotonic(), queue_usbgpu_error_tmux=Mock())
  exec(compile(body, str(source), 'exec'), scope)
  if broken == 'stock':
    with pytest.raises(RuntimeError, match='warmup failed'):
      scope['setup']()
    assert ('load', springbok) not in order
    return
  model, small, stock = scope['setup']()
  assert stock.key == 'cd210'
  assert small.key == ('cd210' if broken in ('load', 'warm', 'both') else scarab)
  assert order[-1] == ('load', springbok)
  assert ('warm', stock.key) in order and ('warm', small.key) in order
  assert order.count(('load', scarab)) == order.count(('load', springbok)) == 1
  if broken == 'warm':
    assert ('close', scarab) in order
  if broken in ('external', 'both'):
    assert model is small and flags == {'UsbGpuStartupFailed': True, 'UsbGpuActive': False}
  else:
    assert model.key == springbok and flags == {'UsbGpuActive': True}


@pytest.mark.parametrize('previous,count,current,prepare,error', [
  (0, 0, 480, True, False), (480, 1, 483, True, True), (480, 0, 483, True, True), (480, 2, 481, False, False),
])
def test_first_vipc_baseline_is_not_a_runtime_camera_drop(previous, count, current, prepare, error):
  from textwrap import dedent
  from unittest.mock import Mock
  text = (Path(__file__).parents[1] / 'modeld.py').read_text(encoding='utf8')
  body = text[text.index('    # tracked dropped frames'):text.index('    bufs = {name: buf_extra')]
  scope = dict(last_vipc_frame_id=previous, run_count=count, meta_main=SimpleNamespace(frame_id=current),
               frame_dropped_filter=SimpleNamespace(update=float), cloudlog=Mock())
  exec(dedent(body), scope)
  assert scope['prepare_only'] is prepare
  assert scope['cloudlog'].error.called is error
  assert scope['cloudlog'].info.called is (prepare and not error)
