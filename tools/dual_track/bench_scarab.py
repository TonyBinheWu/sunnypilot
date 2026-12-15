"""Parked, isolated Scarab test using the same worker and shared NV12 transport as modeld."""
import json
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from openpilot.common import openpilot10_models as packages
from openpilot.cereal import log
from openpilot.selfdrive.modeld.fill_model_msg import PublishState, fill_model_msg, fill_pose_msg, fill_driving_model_data
from openpilot.selfdrive.modeld.sunny_runner import SunnyModelState
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info


def parked():
  root = Path('/data/params/d')
  return all((root / k).read_bytes().strip() == v for k, v in [('IsOffroad', b'1'), ('IsOnroad', b'0'), ('IsEngaged', b'0')])


def check_messages(outputs, state, i, elapsed):
  # Construct real messages in memory without opening live IPC or issuing controls.
  model, pose, driving = (log.Event.new_message() for _ in range(3))
  model.init('modelV2')
  pose.init('cameraOdometry')
  driving.init('drivingModelData')
  stamp = (i+1) * 50_000_000
  fill_model_msg(model, outputs, log.ModelDataV2.Action.new_message(), state, i, i, i, 0., stamp, elapsed, True)
  fill_pose_msg(pose, outputs, i, 0, stamp, True)
  fill_driving_model_data(driving, model)
  with log.Event.from_bytes(model.to_bytes()) as msg:
    md = msg.modelV2
    if not (msg.valid and md.timestampEof == stamp and len(md.leadsV3) == 3 and len(md.laneLines) == 4 and len(md.position.x) == 33):
      raise ValueError('Incomplete modelV2')
  if not (pose.valid and driving.valid and pose.to_bytes() and driving.to_bytes()):
    raise ValueError('Incomplete auxiliary messages')


def bench(width, height, count):
  if not parked():
    raise RuntimeError('Parked test only')
  stride, rows, _, size = get_nv12_info(width, height)
  frames = {k: SimpleNamespace(width=width, height=height, stride=stride, uv_offset=stride*rows,
                               data=np.full(size, 128, np.uint8)) for k in ('img', 'big_img')}
  matrices = {k: np.eye(3, dtype=np.float32) for k in frames}
  context = dict(desire_pulse=np.zeros(8, np.float32), traffic_convention=np.array([1., 0.], np.float32),
                 action_t=np.array([.3, .4], np.float32))
  t = time.monotonic()
  runner = SunnyModelState(width, height, packages.SCARAB)
  load = time.monotonic()-t
  times, plans = [], []
  state = PublishState()
  try:
    for i in range(count+1):
      if not parked():
        raise RuntimeError('Parking state changed')
      if i == count:
        runner.reset()
      for j, buf in enumerate(frames.values()):
        buf.data[:stride*height] = 70+((i % count)*3+j*50) % 150
      t = time.monotonic()
      result = runner.run(frames, matrices, context, False)
      elapsed = time.monotonic()-t
      if result is None or result['plan'].shape != (1, 33, 15) or result['action'].shape != (1, 4):
        raise ValueError('Missing driving outputs')
      if not all(np.isfinite(v).all() for v in result.values()):
        raise ValueError('Non-finite predictions')
      check_messages(result, state, i, elapsed)
      plans.append(result['plan'].copy())
      if i < count:
        times.append(elapsed*1000)
      time.sleep(max(0., .05-(time.monotonic()-t)))
    np.testing.assert_allclose(plans[0], plans[-1], rtol=1e-4, atol=1e-4)
    if np.array_equal(plans[0], plans[count//2]):
      raise ValueError('Unchanging model output')
    return dict(frames=count, messages=count+1, load_s=round(load, 3), p50_p95_p99_max_ms=np.percentile(times, [50,95,99,100]).round(3).tolist(),
                over35=sum(t > 35 for t in times), over50=sum(t > 50 for t in times), reset=True)
  finally:
    runner.close()


if __name__ == '__main__':
  print(json.dumps(bench(1344, 760, 160)))
