"""Paced desktop CPU replay with synthetic model health. No IPC or vehicle input."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace as NS

import cv2
import numpy as np

from openpilot.selfdrive.ui.onroad import scene_occupancy, scene_yolo_preview as preview


class State(dict):
  pass


def run(images, seconds):
  sm = State(modelV2=NS(visionCompute='usbGpu', actionModelSource='usbGpu', frameDropPerc=0, modelExecutionTime=.030),
             carState=NS(canValid=True, canTimeout=False),
             deviceState=NS(started=True, thermalStatus='green', memoryUsagePercent=70, cpuUsagePercent=[40]*4))
  sm.valid = sm.alive = dict.fromkeys(sm, True)
  worker = preview.Preview(range(4))
  start = time.monotonic()
  durations = []
  with TemporaryDirectory() as tmp:
    original = preview.PACKET
    preview.PACKET = Path(tmp) / 'preview.json'
    try:
      for i in range(seconds*20):
        time.sleep(max(0., start + i*.05 - time.monotonic()))
        now = time.monotonic()
        sm.logMonoTime = dict.fromkeys(sm, int(now*1e9))
        sm['modelV2'].frameId = i
        # Each lens supplies one fresh frame every 250 ms.
        frame = None
        if i % 5 in (0, 2):
          frame = NS(frame=i, name='road' if i%5 == 0 else 'wide', image=images[i%len(images)],
                     stamp=now, boot_eof=int(scene_occupancy.camera_clock()*1e9), calibration=(0., 0., 0., 1.3))
        count = worker.published
        worker.tick(sm, frame)
        if worker.published > count:
          durations.append(worker.last_ms)
    finally:
      worker.close()
      preview.PACKET = original
  if not durations or worker.disabled:
    raise RuntimeError("No healthy CPU preview")
  print('published', len(durations), 'Hz', len(durations)/seconds, 'p50/p95 ms', np.percentile(durations, [50,95]).round(2))


if __name__ == '__main__':
  parser = argparse.ArgumentParser()
  parser.add_argument('images', type=Path)
  parser.add_argument('--seconds', type=int, default=20)
  args = parser.parse_args()
  cv2.setNumThreads(1)
  frames = [cv2.imread(str(p)) for p in sorted(args.images.glob('*.jpg'))[-96:]]
  if not frames or any(f is None for f in frames):
    parser.error("Need readable JPEG images")
  run(frames, args.seconds)
