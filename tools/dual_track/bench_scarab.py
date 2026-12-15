"""Parked, isolated Scarab or Springbok test using the same worker and shared NV12 transport as modeld."""
import argparse
import hashlib
import json
import threading
import time
from types import SimpleNamespace

import numpy as np

from openpilot.common import openpilot10_models as packages
from openpilot.cereal import log
from openpilot.selfdrive.modeld.fill_model_msg import PublishState, fill_model_msg, fill_pose_msg, fill_driving_model_data
from openpilot.selfdrive.modeld.sunny_runner import SunnyModelState
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info


def bench(width, height, count, *, textured=False, springbok=False):
  from openpilot.common.params import Params
  from openpilot.selfdrive.alpamayo.carrot import parking_mode, strictly_parked
  params = Params()
  mode = parking_mode(params)
  if mode is None or not strictly_parked(params, mode, wait=True):
    raise RuntimeError('Parked test only')
  if springbok:
    if mode != 'powered_park':
      raise RuntimeError('Powered Park observer required')
    from openpilot.common.realtime import config_realtime_process
    config_realtime_process(7, 54)  # match the real C4 modeld loader
  stop = threading.Event()

  # Refresh the read-only Park observer during worker startup too. A loss
  # of telemetry latches the abort for the remainder of this benchmark.
  def watch():
    try:
      while not stop.wait(.04) and strictly_parked(params, mode):
        pass
    finally:
      stop.set()

  monitor = threading.Thread(target=watch, daemon=True)
  monitor.start()
  try:
    return _run(width, height, count, textured, lambda: not stop.is_set() and parking_mode(params) == mode, springbok)
  finally:
    stop.set()
    monitor.join(timeout=1)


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


def _run(width, height, count, textured, parked, springbok=False):
  if not 2 <= count <= 2000:
    raise ValueError('Expected 2 to 2000 frames')
  if not parked():
    raise RuntimeError('Parked test only')
  stride, rows, _, size = get_nv12_info(width, height)
  frames = {k: SimpleNamespace(width=width, height=height, stride=stride, uv_offset=stride*rows,
                               data=np.full(size, 128, np.uint8)) for k in ('img', 'big_img')}
  matrices = {k: np.eye(3, dtype=np.float32) for k in frames}
  context = dict(desire_pulse=np.zeros(8, np.float32), traffic_convention=np.array([1., 0.], np.float32),
                 action_t=np.array([.3, .4], np.float32))
  digest = hashlib.sha256()
  # Moving detail exercises both NV12 planes and both recurrent buffer sets.
  if textured:
    pattern = np.random.default_rng(10).integers(16, 236, size+256, dtype=np.uint8)
  t = time.monotonic()
  runner = (SunnyModelState(width, height, packages.SCARAB) if not springbok else
            SunnyModelState(width, height, packages.SPRINGBOK, parked_test=True))
  load = time.monotonic()-t
  times, plans = [], []
  state = PublishState()
  try:
    for i in range(count+1):
      if not parked():
        raise RuntimeError('Parking state changed')
      if i == count:
        runner.reset()
      n = i % count
      for j, (name, buf) in enumerate(frames.items()):
        if textured:
          offset = (n*6 + j*68) % 256
          buf.data[:] = pattern[offset:offset+size]
          matrices[name][0, 2] = (n % 8) * (j+1)
        else:
          buf.data[:stride*height] = 70+(n*3+j*50) % 150
      if textured:
        context['desire_pulse'][3] = float(n % 97 in (2, 3))
        context['action_t'][1] = .4 + .01*(n % 4)
      t = time.monotonic()
      try:
        result = runner.run(frames, matrices, context, False)
      except TimeoutError as exc:
        raise TimeoutError(f'Frame {i} timed out after {len(times)} completed frames') from exc
      elapsed = time.monotonic()-t
      if not parked():
        raise RuntimeError('Parking state changed')
      if result is None or result['plan'].shape != (1, 33, 15) or result['action'].shape != (1, 4):
        raise ValueError('Missing driving outputs')
      if not all(np.isfinite(v).all() for v in result.values()):
        raise ValueError('Non-finite predictions')
      for key in sorted(result):
        digest.update(result[key].tobytes())
      check_messages(result, state, i, elapsed)
      plans.append(result['plan'].copy())
      if i < count:
        times.append(elapsed*1000)
      time.sleep(max(0., .05-(time.monotonic()-t)))
    np.testing.assert_allclose(plans[0], plans[-1], rtol=1e-4, atol=1e-4)
    if np.array_equal(plans[0], plans[count//2]):
      raise ValueError('Unchanging model output')
    return dict(frames=count, messages=count+1, load_s=round(load, 3), textured=textured, output_sha256=digest.hexdigest(),
                p50_p95_p99_max_ms=np.percentile(times, [50, 95, 99, 100]).round(3).tolist(),
                over35=sum(t > 35 for t in times), over50=sum(t > 50 for t in times), reset=True)
  finally:
    runner.close()


if __name__ == '__main__':
  cli = argparse.ArgumentParser(description=__doc__)
  cli.add_argument('--frames', type=int, default=160)
  cli.add_argument('--textured', action='store_true')
  cli.add_argument('--springbok', action='store_true', help='Test the stock Chestnut model in powered Park')
  args = cli.parse_args()
  print(json.dumps(bench(1344, 760, args.frames, textured=args.textured, springbok=args.springbok)))
