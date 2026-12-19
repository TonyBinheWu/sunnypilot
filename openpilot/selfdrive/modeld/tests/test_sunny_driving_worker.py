import os
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, call

import numpy as np
import pytest

from openpilot.selfdrive.modeld import sunny_worker as worker
from openpilot.selfdrive.modeld.egpu_output_slot import CAPACITY, VERSION, OutputSlot, describe


@pytest.mark.parametrize('use_slot', [False, True])
def test_chestnut_worker_warms_and_serves_only_the_selected_driving_model(monkeypatch, use_slot):
  engine = Mock(chestnut=True, adapter=SimpleNamespace(_road_key='road', _wide_key='wide', numpy_inputs={'nav_map': None}))
  engine.run.return_value = {'trajectory': np.arange(12, dtype=np.float32), '_sunny_legacy_meta': True}
  connection = Mock()
  connection.recv.side_effect = ['reset', ({}, {}), EOFError]
  gpu = Mock()
  gpu.error_state.host.view.return_value = [0]
  workload = Mock()
  shared_owner = Mock()
  monkeypatch.setitem(sys.modules, 'tinygrad', SimpleNamespace(Device={'AMD': gpu}))
  monkeypatch.setitem(sys.modules, 'openpilot.selfdrive.modeld.gpu_workload', SimpleNamespace(GpuWorkload=workload))
  monkeypatch.setitem(sys.modules, 'openpilot.selfdrive.ui.onroad.scene_shared_gpu', SimpleNamespace(SharedOwner=shared_owner))
  monkeypatch.setattr(worker.sys, 'argv', ['worker', 'driving-model', '2', '2', '3', '4', '1'])
  monkeypatch.setattr(worker, 'threading', SimpleNamespace(Thread=Mock()))
  monkeypatch.setattr(worker, 'mmap', SimpleNamespace(mmap=lambda *_: bytearray(32)))
  monkeypatch.setattr(worker, 'Connection', lambda _: connection)
  monkeypatch.setattr(worker, 'load_engine', Mock(return_value=engine))
  with tempfile.TemporaryFile() as f:
    if use_slot:
      f.truncate(CAPACITY)
      worker.sys.argv.extend(['--output-slot', str(os.dup(f.fileno()))])
    worker.main()
    if use_slot:
      spec = describe(engine.run.return_value)
      reader = OutputSlot(f.fileno(), spec, writer=False)
      assert connection.send.call_args_list == [call((True, (VERSION, ['nav_map'], spec))), call((True, None)), call((True, 1))]
      data = reader.receive(1)
      reader.close()
      np.testing.assert_array_equal(data['trajectory'], engine.run.return_value['trajectory'])
      assert data['_sunny_legacy_meta'] is True
    else:
      assert connection.send.call_args_list == [call((True, ['nav_map'])), call((True, None)), call((True, engine.run.return_value))]
  worker.load_engine.assert_called_once_with('driving-model', 2, 2)
  assert engine.run.call_count == 4 and engine.reset.call_count == 2
  workload.assert_called_once_with(gpu, 'driving-model')
  workload.return_value.completed.assert_called_once()
  shared_owner.open.assert_not_called()
  connection.close.assert_called_once()
