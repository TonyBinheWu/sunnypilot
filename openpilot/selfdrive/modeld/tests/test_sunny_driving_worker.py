import sys
from types import SimpleNamespace
from unittest.mock import Mock, call

from openpilot.selfdrive.modeld import sunny_worker as worker


def test_chestnut_worker_warms_and_serves_only_the_selected_driving_model(monkeypatch):
  adapter = SimpleNamespace(_road_key='road', _wide_key='wide', numpy_inputs={'nav_map': None},
                            nv12_info=(2, 2, 1, 16), is_native=True, frame_copy_size=6, warp_frame_size=6)
  engine = Mock(chestnut=True, adapter=adapter)
  engine.run.return_value = {'trajectory': 'driving output'}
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
  worker.main()
  worker.load_engine.assert_called_once_with('driving-model', 2, 2)
  assert engine.run.call_count == 4 and engine.reset.call_count == 2
  ready = {'views': ['nav_map'], 'camera_bytes': 6}
  assert connection.send.call_args_list == [call((True, ready)), call((True, None)), call((True, engine.run.return_value))]
  assert engine.power_guard.check.call_count == 7
  assert gpu.synchronize.call_count == 2
  frames = engine.run.call_args.args[0]
  assert [len(frames[k]) for k in ('road', 'wide')] == [6, 6]
  assert frames['wide'].ctypes.data - frames['road'].ctypes.data == 16
  workload.assert_called_once_with(gpu, 'driving-model')
  workload.return_value.completed.assert_called_once()
  shared_owner.open.assert_not_called()
  connection.close.assert_called_once()
