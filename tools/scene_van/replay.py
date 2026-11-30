"""Replay independent KITTI source images at the native display cadence and count visible subtype updates."""
import argparse
from collections import Counter, defaultdict
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
import time
from zipfile import ZipFile

import cv2

from openpilot.selfdrive.ui.onroad import scene_objects
from openpilot.selfdrive.ui.onroad.scene_body_results import AsyncBodies, apply_results, exposure
from openpilot.selfdrive.ui.onroad.scene_occupancy import camera_clock
from openpilot.selfdrive.ui.onroad.scene_yolox import CPU_THRESHOLD, GPU_THRESHOLD, INPUT, QUALITY_INPUT, YoloDetector
from tools.carrot_mapping.evaluate_scene_motion import geometry
from tools.scene_van.evaluate import iou, nv12_frame, track_samples


class RecordedDetector:
  def __init__(self, backend):
    self.backend = backend

  def detect(self, pixels):
    self.detections = self.backend.detect(pixels)
    return self.detections


def run(directory, labels, calibration, mode, cadence, limit):
  chosen, appearances = track_samples(labels)
  with ZipFile(calibration) as archive:
    intrinsics = {Path(n).stem: geometry(archive.read(n).decode().splitlines()) for n in archive.namelist() if n.endswith('.txt')}
  backend = YoloDetector(GPU_THRESHOLD, QUALITY_INPUT) if mode == 'quality' else YoloDetector(CPU_THRESHOLD, INPUT)
  detector = RecordedDetector(backend)
  records = []
  displayed = defaultdict(set)
  with TemporaryDirectory() as tmp:
    root = Path(tmp)
    body_path, scene_path = root/'bodies.json', root/'objects.json'
    bodies = AsyncBodies(body_path)
    stop = Event()
    scene_file = Lock()

    def read_display():
      while not stop.wait(.10):  # RealityScene.draw refreshes its object layer every 100 ms.
        try:
          with scene_file:
            packet = json.loads(scene_path.read_text())
        except (OSError, ValueError):
          continue
        now, boot = time.monotonic(), camera_clock()
        if scene_objects.fresh_packet(packet, now, boot):
          for key, index in apply_results(packet, now, boot, body_path):
            displayed[key].add(index)

    observer = Thread(target=read_display)
    observer.start()
    try:
      for counter, ((seq, frame_id), selected) in enumerate(chosen.items()):
        if limit and counter >= limit:
          break
        path = directory/seq/f'{frame_id:06}.png'
        if not path.is_file():
          path = directory/f'{seq}-{frame_id:06}.png'
        image = cv2.imread(str(path))
        if image is None:
          raise FileNotFoundError(path)
        source = nv12_frame(image)
        stamp, boot = time.monotonic(), round(camera_clock()*1e9)
        source = replace(source, frame=frame_id, eof=boot)
        w, h = source.width, source.height
        inv, focal = intrinsics[seq]
        preview = scene_objects.resized_bgr(source, *scene_objects.preview_size(w, h))
        frame = scene_objects.LensFrame('road', frame_id, boot, stamp, preview, (w, h), inv, (0., 0., 0., 1.65), focal, None, source)
        # The frozen sample selects nonconsecutive track appearances. Each one
        # starts independently; identities and motion never cross a sequence gap.
        lens = scene_objects.Lens('road', None, bodies)
        observations = [(frame, *lens.classify(frame, detector))]
        packet = scene_objects.combine(observations)
        temporary = scene_path.with_suffix('.tmp')
        temporary.write_text(json.dumps(packet))
        with scene_file:
          temporary.replace(scene_path)
        for group, rows in [('track', selected), ('appearances', appearances[seq, frame_id])]:
          for kind, _, (x, y, x1, y1) in rows:
            target = x/w, y/h, (x1-x)/w, (y1-y)/h
            overlap, index = max(((iou(target, b), i) for i, (k,b) in enumerate(detector.detections) if k in ('bus','car','truck')),
                                 default=(0., -1))
            records.append((group, kind, exposure(frame), index if overlap >= .5 else -1, (x1-x)))
        time.sleep(max(.025, cadence - (time.monotonic()-stamp)))
      time.sleep(.65)
    finally:
      stop.set()
      observer.join()
      bodies.pool.shutdown()
  totals = defaultdict(Counter)
  for group, kind, key, index, width in records:
    totals[group, kind]['total'] += 1
    totals[group, kind]['detected'] += int(index >= 0)
    visible = index in displayed.get(key, ())
    totals[group, kind]['displayed_van'] += int(visible)
    if group == 'track' and kind == 'Van':
      bucket = '<120px' if width < 120 else '120–239px' if width < 240 else '>=240px'
      totals['van-width', bucket]['total'] += 1
      totals['van-width', bucket]['displayed_van'] += int(visible)
  print(json.dumps({' '.join(k):v for k,v in sorted(totals.items())}, ensure_ascii=False, indent=2))


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--images', type=Path, required=True, help='tracking training/image_02 directory')
  parser.add_argument('--labels', type=Path, required=True, help='data_tracking_label_2.zip')
  parser.add_argument('--calibration', type=Path, required=True, help='data_tracking_calib.zip')
  parser.add_argument('--detector', choices=('nano', 'quality'), default='nano')
  parser.add_argument('--cadence', type=float, default=.25)
  parser.add_argument('--limit', type=int, default=0)
  args = parser.parse_args()
  run(args.images, args.labels, args.calibration, args.detector, args.cadence, args.limit)


if __name__ == '__main__':
  main()
