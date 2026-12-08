"""Parked same-owner timing comparison for the sunnypilot catalog worker on USB AMD."""
import hashlib
import json
import math
import os
import time

import numpy as np

from .gpu_priority_bench import DriveFirst, PERIOD, metric


def timing_run(steps, drive, detect=None, budget=None, *, clock=time.monotonic, sleep=time.sleep):
  release = clock()
  drive_times, slack, jobs = [], [], []
  late = missed = 0
  lens_counts = [0, 0]
  for _ in range(steps):
    sleep(max(0., release - clock()))
    start = clock()
    drive()
    end = clock()
    deadline = release + PERIOD
    drive_times.append(end - start)
    slack.append(deadline - end)
    late += int(end > deadline)
    if budget is not None:
      budget.drive_completed(end, deadline)
      if budget.admit(end, deadline, release):
        lens = len(jobs) % 2
        detect(lens)
        finish = clock()
        jobs.append(finish - end)
        lens_counts[lens] += 1
        budget.completed(end, finish, deadline)
    skipped = max(0, math.floor((clock() - deadline) / PERIOD))
    missed += skipped
    release = deadline + skipped * PERIOD
  return dict(driving=metric(drive_times), slack=metric(slack), detection=metric(jobs),
              deadline_misses=late, skipped_releases=missed, lens_runs=lens_counts,
              suspended=bool(budget and budget.suspended))


def compare(args):
  import cv2
  from openpilot.common import sunny_models
  from openpilot.selfdrive.ui.onroad.scene_shared_gpu import qualification, save_comparison
  from openpilot.selfdrive.modeld.sunny_worker import load_engine
  from openpilot.selfdrive.ui.onroad.scene_chestnut import TinyYolo
  from openpilot.selfdrive.ui.onroad.scene_yolox import ROAD_INPUT, MODEL_SHA256, padded_input
  from openpilot.system.camerad.cameras.nv12_info import get_nv12_info

  key = sunny_models.key_for(True, boot=True)
  if sunny_models.internal_primary(boot=True) or not sunny_models.catalog().get(key, {}).get('big'):
    raise ValueError("this benchmark needs a boot-selected sunnypilot catalog USB driving model")
  with args.model.open('rb') as f:
    if hashlib.file_digest(f, 'sha256').hexdigest() != MODEL_SHA256:
      raise ValueError("drive-first comparison requires the shipped YOLOX-Nano weights")
  dims = next(((w, h) for w, h in ((1344, 760), (1928, 1208))
               if args.road.stat().st_size == args.wide.stat().st_size == get_nv12_info(w, h)[3]), None)
  if dims is None:
    raise ValueError("expected a pair of native padded C4 or C3X NV12 frames")
  width, height = dims
  raw = [np.fromfile(path, np.uint8) for path in (args.road, args.wide)]
  stride, rows, _, _ = get_nv12_info(width, height)
  inputs = []
  for buf in raw:
    y = buf[:stride*rows].reshape(rows, stride)[:height, :width]
    uv = buf[stride*rows:stride*(rows+height//2)].reshape(height//2, stride//2, 2)[:, :width//2]
    inputs.append(padded_input(cv2.cvtColorTwoPlane(y, uv, cv2.COLOR_YUV2BGR_NV12), ROAD_INPUT)[0])
  if np.array_equal(*inputs):
    raise ValueError("duplicate road and wide exposures")

  path, _ = qualification(key, width, height)
  path.unlink(missing_ok=True)  # A failed or interrupted repeat must revoke old timings.

  def check_device(dev):
    is_usb = dev.is_usb() if callable(dev.is_usb) else dev.is_usb
    if not is_usb or dev.arch != 'gfx1200':
      raise RuntimeError("expected the driving worker's gfx1200 Chestnut")

  os.environ['PARALLEL'] = '0'
  engine = load_engine(key, width, height, check_device)
  from tinygrad import Device
  gpu = Device['AMD']
  frames = dict(zip((engine.adapter._road_key, engine.adapter._wide_key), raw, strict=True))
  transforms = {name: np.eye(3, dtype=np.float32) for name in ('img', 'big_img')}
  commands = dict(desire_pulse=np.zeros(8), lateral_control_params=np.zeros(2), action_t=np.zeros(2),
                  traffic_convention=np.array([1., 0.]))

  def drive():
    engine.run(frames, transforms, commands)
    if gpu.error_state.host.view(fmt='q')[0]:
      raise RuntimeError("AMD reported a driving inference error")

  for _ in range(3):
    drive()
  engine.reset()
  steps = 2 * args.pairs
  baseline = timing_run(steps, drive)
  # Load only after baseline, in the same process and pinned runtime that owns the card.
  detector = TinyYolo('AMD', .15)

  def detect(lens):
    return detector.infer(inputs[lens])

  warm = []
  for i in range(15):
    started = time.monotonic()
    detect(i % 2)
    if i >= 3:
      warm.append(time.monotonic() - started)
  budget = DriveFirst(1000 * max(warm) * 1.25)
  engine.reset()
  shared = timing_run(steps, drive, detect, budget)
  within = (min(shared['lens_runs']) >= 5 and not shared['suspended']
            and baseline['deadline_misses'] == shared['deadline_misses'] == 0
            and baseline['skipped_releases'] == shared['skipped_releases'] == 0)
  save_comparison(key, width, height, budget.cost, within)
  print(json.dumps(dict(model=key, detector='YOLOX-Nano', detector_sha256=MODEL_SHA256, detector_input=ROAD_INPUT, runtime=sunny_models.RUNTIME_REF, gpu=gpu.arch, period_ms=PERIOD*1000,
                        baseline=baseline, shared=shared, warmup=metric(warm), both_lenses_within_budget=within,
                        cost_ms=round(budget.cost*1000, 2), reserve_ms=budget.reserve*1000)), flush=True)
