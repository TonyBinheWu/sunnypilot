"""Run the modeld boot decisions without opening camera, USB or control sockets."""
import ast
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from openpilot.common import device_inference, sunny_models
from openpilot.selfdrive.modeld import egpu_power_guard


@pytest.mark.parametrize('marker', ['/AGNOS', '/TICI', None])
def test_hardware_markers_are_independent_of_environment(marker, monkeypatch):
  monkeypatch.setenv('SIMULATION', '1')
  monkeypatch.setenv('CARROT_PAIRED_REPLAY', '1')
  code = Path(device_inference.__file__).read_text()
  namespace = {}
  with monkeypatch.context() as context:
    context.setattr(os.path, 'isfile', lambda name: name == marker)
    exec(compile(code, '<device policy>', 'exec'), namespace)
  assert namespace['STANDARD_ONLY'] is (marker is not None)


@pytest.mark.parametrize('present', [False, True])
@pytest.mark.parametrize('previous_failure', [False, True])
@pytest.mark.parametrize('large', [None, sunny_models.ETCW_CHOICE, sunny_models.LAT2V])
def test_device_boot_keeps_preferences_and_never_waits_for_or_loads_gpu(monkeypatch, tmp_path, present, previous_failure, large):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setenv('CARROT_PAIRED_REPLAY', '1')
  monkeypatch.setattr(sunny_models, 'STANDARD_ONLY', True)
  monkeypatch.setattr(sunny_models, 'key_for', lambda big, boot: large if big else 'selected-local')
  sunny_models.save('primary', 'auto')
  before = sunny_models.prefs()
  assert not sunny_models.internal_primary() and not sunny_models.lat2v_install_requested(False, None, None)
  modeld = Path(sunny_models.__file__).parents[1] / 'selfdrive/modeld/modeld.py'
  main = next(n for n in ast.parse(modeld.read_text(encoding='utf8')).body if isinstance(n, ast.FunctionDef) and n.name == 'main')
  load = next(i for i, n in enumerate(main.body) if isinstance(n, ast.ImportFrom) and n.module == 'openpilot.selfdrive.modeld.sunny_runner')
  end = next(i for i, n in enumerate(main.body) if isinstance(n, ast.Assign)
             and isinstance(n.targets[0], ast.Name) and n.targets[0].id == 'use_wide_camera')
  flags = {'UsbGpuHardwareSeen': True, 'UsbGpuStartupFailed': previous_failure}
  scope = {'sunny_models': sunny_models, 'cloudlog': SimpleNamespace(warning=lambda *args: None),
           'os': os, 'SIMULATION': True, 'demo': True,
           'params': SimpleNamespace(get_bool=flags.get, put_bool=flags.__setitem__),
           'usbgpu_compiled_path': lambda: Path('model.pkl'), 'usbgpu_present': lambda: present,
           'queue_usbgpu_error_tmux': pytest.fail, 'wait_for_usbgpu_present': pytest.fail}
  exec(compile(ast.Module(body=main.body[load+1:end], type_ignores=[]), str(modeld), 'exec'), scope)
  assert scope['internal_primary'] and scope['sunny_small'] == 'selected-local'
  assert not scope['USBGPU'] and not scope['paired_replay'] and not scope['lat2v_requested']
  assert not flags['UsbGpuLoading'] and not flags['UsbGpuActive']
  assert flags['UsbGpuPresent'] is present and flags['UsbGpuStartupFailed'] is previous_failure
  assert sunny_models.prefs() == before


def test_manual_external_path_also_closed(monkeypatch):
  monkeypatch.setattr(egpu_power_guard, 'STANDARD_ONLY', True)
  monkeypatch.setenv('CARROT_SOCKET_WATTS', '180')
  monkeypatch.setattr(egpu_power_guard, 'socket_sample', pytest.fail)
  with pytest.raises(egpu_power_guard.PowerFault, match='standard device'):
    egpu_power_guard.preflight()
