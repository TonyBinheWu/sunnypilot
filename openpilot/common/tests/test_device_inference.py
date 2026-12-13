"""Run the modeld boot decisions without opening camera, USB or control sockets."""
import os
from pathlib import Path

import pytest

from openpilot.common import device_inference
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


@pytest.mark.parametrize('primary', ['internal', 'auto'])
def test_restored_boot_preference(monkeypatch, tmp_path, primary):
  from openpilot.common import sunny_models
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  sunny_models.save('primary', primary)
  assert sunny_models.internal_primary() == (primary == 'internal')


def test_manual_external_path_also_closed(monkeypatch):
  monkeypatch.setattr(egpu_power_guard, 'STANDARD_ONLY', True)
  monkeypatch.setenv('CARROT_SOCKET_WATTS', '180')
  monkeypatch.setattr(egpu_power_guard, 'socket_sample', pytest.fail)
  with pytest.raises(egpu_power_guard.PowerFault, match='standard device'):
    egpu_power_guard.preflight()
