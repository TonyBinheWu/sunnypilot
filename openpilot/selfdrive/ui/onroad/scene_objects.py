"""Display-only, timestamped ROAD and WIDE_ROAD classifications."""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import time

import numpy as np

from openpilot.selfdrive.ui.onroad.scene_occupancy import camera_clock
from openpilot.selfdrive.ui.onroad.scene_van import CameraPixels
from openpilot.selfdrive.ui.onroad.scene_body_results import AsyncBodies, apply_results, exposure, merge_counts
from openpilot.selfdrive.ui.onroad.scene_signals import SignalDirection, SignalHeads, refreshed_boxes, signal_motion, visible_signals

PACKET = Path('/dev/shm/driving-scene-objects.json')
MODEL = Path(__file__).resolve().parents[2] / 'carrot/web/vendor/bev-detector/efficientdet_lite0.tflite'
CLASSES = {0: 'person', 1: 'bicycle', 2: 'car', 3: 'motorcycle', 5: 'bus', 7: 'truck', 9: 'traffic light'}
DISPLAY_CLASSES = (frozenset(CLASSES.values()) - {'traffic light'}) | {'van'}


def anchors():
  # Fixed anchors embedded in this EfficientDet-Lite0's MediaPipe metadata.
  values = []
  for count in (40, 20, 10, 5, 3):
    for row in range(count):
      for col in range(count):
        for scale in (1., 2**(1/3), 2**(2/3)):
          size = 3 * scale / count
          for aspect in (1., math.sqrt(2), 1/math.sqrt(2)):
            values.append(((col + .5)/count, (row + .5)/count, size*aspect, size/aspect))
  return np.array(values, dtype=np.float32)


def preview_size(width, height, limit=640):
  # NV12 chroma is sampled at half resolution in both dimensions.
  scale = min(1., limit / max(width, height))
  return max(2, 2*round(width*scale/2)), max(2, 2*round(height*scale/2))


def detector_input(bgr):
  import cv2

  height, width = bgr.shape[:2]
  scale = 320 / max(width, height)
  w, h = max(1, round(width * scale)), max(1, round(height * scale))
  image = bgr if (width, height) == (w, h) else cv2.resize(bgr, (w, h))
  left, top = (320 - w) // 2, (320 - h) // 2
  if w != 320 or h != 320:
    image = cv2.copyMakeBorder(image, top, 320 - h - top, left, 320 - w - left, cv2.BORDER_CONSTANT, value=(114, 114, 114))
  return image, (left, top, w, h)


def camera_boxes(boxes, viewport):
  # Restore normalized xywh in the uncropped sensor image. Preserve clipped
  # coordinates so a detection in the border cannot acquire a ground contact.
  left, top, width, height = viewport
  return (boxes * 320 - [left, top, 0, 0]) / [width, height, width, height]


def create_detector(*, compact=False):
  # The primary scene detector stays independent of the optional display preview, and always runs on the CPU.
  # The C3X and the C4 use the same network, on one thread. compact: a C4, which gives the spare detector one thread too.
  from openpilot.selfdrive.ui.onroad.scene_yolox import SCENE_INPUT, YoloDetector
  try:
    return YoloDetector(side=SCENE_INPUT, adapt_to_budget=True)
  except Exception:  # ONNX Runtime has independent native load/graph exception types.
    import logging
    logging.getLogger(__name__).exception('YOLOX unavailable, using EfficientDet')
  return RoadDetector(threads=1 if compact else 2)


class RoadDetector:
  last_backend = "efficientdet-cpu"

  def __init__(self, threads=2):
    self.anchors = anchors()
    try:
      from ai_edge_litert.interpreter import Interpreter
    except ImportError:
      import cv2

      self.interpreter = None
      cv2.setNumThreads(threads)
      self.net = cv2.dnn.readNetFromTFLite(np.fromfile(MODEL, dtype=np.uint8))
    else:
      self.interpreter = Interpreter(model_path=str(MODEL), num_threads=threads)
      self.interpreter.allocate_tensors()
      self.input_index = self.interpreter.get_input_details()[0]['index']
      outputs = {info['name']: info['index'] for info in self.interpreter.get_output_details()}
      self.output_indices = (outputs['StatefulPartitionedCall:1'], outputs['StatefulPartitionedCall:0'])

  def detect(self, bgr):
    import cv2
    bgr, viewport = detector_input(bgr)
    if self.interpreter is None:
      self.net.setInput(cv2.dnn.blobFromImage(bgr, 1., (320, 320), swapRB=True))
      scores, offsets = self.net.forward(['StatefulPartitionedCall:1', 'StatefulPartitionedCall:0'])
    else:
      rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
      self.interpreter.set_tensor(self.input_index, rgb[None])
      self.interpreter.invoke()
      scores, offsets = (self.interpreter.get_tensor(i) for i in self.output_indices)
    labels = scores[0].argmax(axis=1)
    conf = scores[0, np.arange(len(labels)), labels]
    keep = (conf >= .5) & np.isin(labels, list(CLASSES))
    if not keep.any():
      return []
    xy, wh = np.split(self.anchors[keep], 2, axis=1)
    dy, dx, dh, dw = offsets[0, keep].T
    center = xy + np.column_stack((dx, dy)) * wh
    extent = np.exp(np.clip(np.column_stack((dw, dh)), -5, 5)) * wh
    boxes = camera_boxes(np.column_stack((center - extent / 2, extent)), viewport)
    # Reject detections supported wholly by letterbox padding.
    visible = np.all((boxes[:, :2] < 1) & (boxes[:, :2] + boxes[:, 2:] > 0), axis=1)
    boxes, labels, conf = boxes[visible], labels[keep][visible], conf[keep][visible]
    if not len(boxes):
      return []
    indices = cv2.dnn.NMSBoxesBatched(boxes.tolist(), conf.tolist(), labels.tolist(), .49, .45)
    indices = np.asarray(indices, dtype=int).ravel()
    selected = np.concatenate((indices[labels[indices] != 9][:24], indices[labels[indices] == 9][:12]))
    return [(CLASSES[labels[i]], boxes[i]) for i in selected]


def project(box, size, inverse, height):
  x, y, w, h = box
  u, v = x + w / 2, y + h
  if not (w > 0 and h > 0 and 0 < u < 1 and 0 < v < .99):
    return None
  ray = inverse @ (u * size[0], v * size[1], 1.)
  if not np.isfinite(ray).all() or ray[2] <= .01:
    return None
  forward, lateral = ray[:2] * (height / ray[2])
  if 1 <= forward <= 65 and abs(lateral) <= 18:
    return float(forward), float(lateral)
  return None


STOP_SIGN = .65  # m across, usual in towns


def place_sign(box, frame):
  """Forward and right in m from the apparent size: the sign is not on the ground."""
  x, y, w, h = box
  across = max(w * frame.size[0], h * frame.size[1])
  if frame.inverse is None or not frame.focal_length or across < 6 or min(x, y) <= 0 or x + w >= 1:
    return None
  ray = frame.inverse @ ((x + w/2) * frame.size[0], (y + h/2) * frame.size[1], 1.)
  if not np.isfinite(ray).all() or ray[0] <= 0:
    return None
  forward = STOP_SIGN * frame.focal_length / across
  lateral = forward * ray[1] / ray[0]
  return (float(forward), float(lateral)) if 3 <= forward <= 45 and abs(lateral) <= 14 else None


def read_stop_signs(now, path=None):
  """(exposure, ((forward, right), ...)) of the latest picture, or (None, ())."""
  try:
    with (path or PACKET).open('rb') as f:
      packet = json.loads(f.read(32768))
    packet = visible_packet(packet, now, camera_clock())
    if fresh_packet(packet, now, camera_clock()):
      return packet['eof'] * 1e-9, tuple((float(d), float(y)) for d, y in packet.get('stopSigns', ())[:4]
                                         if 3 <= d <= 45 and abs(y) <= 14)
  except (OSError, ValueError, TypeError, KeyError, AttributeError):
    pass
  return None, ()


def fresh_packet(packet, now, boot):
  return (0 <= now - packet['eof'] * 1e-9 < .65
          and ('bootEof' not in packet or 0 <= boot - packet['bootEof'] * 1e-9 < .65))


def visible_packet(packet, now, boot):
  previous = packet.get('previousPair')
  return previous if previous is not None and fresh_packet(previous, now, boot) else packet


def positioned_objects(packet, positions_only=False):
  objects = []
  for item in packet['objects'][:24]:
    kind, d, y, *extra = item
    heading = extra[0] if extra else None
    if positions_only and 1 <= d <= 65 and abs(y) <= 18:
      objects.append((None, d, y, None))
    elif kind in DISPLAY_CLASSES and 1 <= d <= 65 and abs(y) <= 18 and (heading is None or math.isfinite(heading)):
      objects.append((kind, d, y, heading))
  return objects


def display_objects(packet, now, boot, surface=None):
  """Join late CPU results only to their own exposure, never the cluster or CAN."""
  objects = positioned_objects(packet)
  if packet.get('depthPairs'):
    from openpilot.selfdrive.ui.onroad.scene_depth import refine_display
    from openpilot.selfdrive.ui.onroad.scene_occupancy import read_surface
    objects = refine_display(objects, packet, surface if surface is not None else read_surface(now))
  if not packet.get('previewLenses') or len(objects) >= 24:
    return objects
  from openpilot.selfdrive.ui.onroad.scene_yolo_preview import MAX_PACKET_BYTES, PACKET as preview_path
  try:
    with preview_path.open('rb') as stream:
      row = json.loads(stream.read(MAX_PACKET_BYTES))
    lens = row['lens']
    if (lens not in packet['previewLenses'] or packet['sources'].get(lens) != [row['frame'], row['eof']]
        or not 0 <= now-row['stamp'] < .65 or not 0 <= boot-row['eof']*1e-9 < .65):
      return objects
    for kind, d, y in row['points'][:24]:
      if kind not in DISPLAY_CLASSES or not (1 <= d <= 65 and abs(y) <= 18):
        continue
      # Keep the established track, including its heading and refined body type.
      if any((kind == existing or {kind, existing} <= {'car', 'van', 'truck', 'bus'})
             and abs(d-x) < 1.5+.07*x and abs(y-lat) < .65+.025*x for existing, x, lat, _ in objects):
        continue
      objects.append((kind, d, y, None))
      if len(objects) >= 24:
        break
  except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
    pass
  return objects


def signal_sources(packet, now, boot):
  if 'signalSamples' in packet:
    return {lens: (stamp, motion, rows) for lens, (stamp, eof, motion, rows) in packet['signalSamples'].items()
            if rows and 0 <= now-stamp < .55 and 0 <= boot-eof*1e-9 < .55}
  if not fresh_packet(packet, now, boot):
    return {}
  previous = packet.get('previousPair')
  old_heads = previous.get('signalHeads', {}) if previous and fresh_packet(previous, now, boot) else {}
  heads = {k: v for k, v in old_heads.items() if k not in packet.get('sources', {})}
  heads.update(packet.get('signalHeads', {}))
  return heads


def unlocated_signal(packet, now, boot):
  # A camera can still see the housing when calibration or ego pose is missing.
  horizontal = packet.get('unlocatedSignal')
  if type(horizontal) is bool and fresh_packet(packet, now, boot):
    return SignalDirection('hud', .5, .17, horizontal, 'unknown', .5)
  return None


def signal_hint(sm, now, started_frame=None):
  """Independent HUD fallback when a signal has no measured world position."""
  from openpilot.selfdrive.ui.onroad.scene_yolo_preview import yolo_signal

  observation = yolo_signal(now, camera_clock())
  horizontal, ttl = observation or (False, 0.)
  color = 'unknown'
  service = 'longitudinalPlan'
  if sm.valid.get(service, False) and (started_frame is None or sm.recv_frame[service] >= started_frame):
    plan = sm[service]
    age = now - sm.logMonoTime[service]*1e-9
    if 0 <= age < .5 and not getattr(plan, 'signalDetectionSuspended', False):
      # The planner reports 2 on every free road, that is no traffic light by itself.
      color = {1: 'red', 2: 'green' if observation else 'unknown'}.get(getattr(plan, 'trafficState', 0), 'unknown')
      if color != 'unknown':
        ttl = .5-age
  if ttl <= 0:
    return None, 0
  return (horizontal, color, {'red': 1/6, 'green': 5/6}.get(color, .5)), int(ttl*1000)


def cockpit_classifications(now, *, with_stamp=False, with_lenses=False):
  """Return the same exposure as the C4 chase view, with its remaining lifetime."""
  try:
    with PACKET.open('rb') as file:
      packet = json.loads(file.read(32768))
    boot = camera_clock()
    heads = signal_sources(packet, now, boot)
    heads = {lens: row for lens, row in heads.items() if 0 <= now-row[0] < .55}
    lights = list(visible_signals(heads, now))
    deadlines = []
    for stamp, (speed, rate), rows in heads.values():
      limit = .55
      if (speed or rate) and any(row[0] == 'bearing' for row in rows):
        limit = min(.35, 4.0/speed if speed else .35)
      if stamp+limit > now:
        deadlines.append(stamp+limit)
    light_ttl = int((min(deadlines)-now)*1000) if lights and deadlines else 0
    if not lights and (hint := unlocated_signal(packet, now, boot)):
      lights = [hint]
      light_ttl = int((.65 - max(now - packet['eof']*1e-9, boot - packet['bootEof']*1e-9))*1000)
    packet = visible_packet(packet, now, boot)
    if fresh_packet(packet, now, boot):
      apply_results(packet, now, boot)
      age = max(now - packet['eof'] * 1e-9, boot - packet['bootEof'] * 1e-9)
      result = display_objects(packet, now, boot), max(0, int((.65 - age) * 1000)), lights, max(0, light_ttl)
      result = (*result, packet['eof'] * 1e-9) if with_stamp else result
      return (*result, tuple(packet.get('sources', ()))) if with_lenses else result
    result = [], 0, lights, max(0, light_ttl)
    result = (*result, None) if with_stamp else result
    return (*result, ()) if with_lenses else result
  except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
    pass
  result = ([], 0, [], 0, None) if with_stamp else ([], 0, [], 0)
  return (*result, ()) if with_lenses else result


def read_scene(now, *, positions_only=False, include_signals=False, with_stamp=False, with_lenses=False, surface=None):
  empty = ((), (), (), ()) if include_signals else ((), (), ())
  if with_stamp:
    empty = (*empty, None)
  if with_lenses:
    empty = (*empty, ())
  try:
    with PACKET.open('rb') as f:
      packet = json.loads(f.read(32768))
    boot = camera_clock()
    signals = ()
    if include_signals:
      signals = visible_signals(signal_sources(packet, now, boot), now)
      if not signals and (hint := unlocated_signal(packet, now, boot)):
        signals = (hint,)
    packet = visible_packet(packet, now, boot)
    if not fresh_packet(packet, now, boot):
      if include_signals:
        nothing = ((), (), (), signals, None) if with_stamp else ((), (), (), signals)
        return (*nothing, ()) if with_lenses else nothing
      return empty
    if not positions_only:
      apply_results(packet, now, boot)
    objects = positioned_objects(packet, True) if positions_only else display_objects(packet, now, boot, surface)
    arms = tuple(tuple((x,z) for x,z in line) for line in packet.get('junction', [])[:8]
                 if 2 <= len(line) <= 16 and all(math.isfinite(x) and math.isfinite(z) and abs(x)<75 and abs(z)<110 for x,z in line))
    unplaced = tuple((kind, count) for kind, count in packet.get('unplaced', {}).items()
                     if kind in DISPLAY_CLASSES and type(count) is int and 0 < count <= 24)
    scene = (tuple(objects), arms, () if positions_only else unplaced)
    if include_signals:
      scene = (*scene, signals)
    scene = (*scene, packet['eof'] * 1e-9) if with_stamp else scene
    return (*scene, tuple(packet.get('sources', ()))) if with_lenses else scene
  except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
    return empty


def read_objects(now):
  return read_scene(now)[0]


@dataclass
class LensFrame:
  name: str
  frame: int
  boot_eof: int
  stamp: float
  image: np.ndarray
  size: tuple[int, int]
  inverse: np.ndarray | None
  calibration: tuple
  focal_length: float
  ego: tuple | None
  source: CameraPixels | None = None
  body_slots: dict | None = None
  signals: tuple = ()
  standstill: bool = False
  paint_masks: tuple = ()
  signal_boxes: tuple = ()
  stop_signs: tuple = ()
  image_detections: int = 0
  signal_count: int = 0
  preview_requested: bool = False
  parking: tuple | None = None
  buses: list | None = None  # seen whole by the road camera, for navigation/bus_signal.py


def resized_bgr(buf, width, height, crop=None):
  import cv2
  raw = np.frombuffer(buf.data, dtype=np.uint8)
  rows, stride, uv = buf.height, buf.stride, buf.uv_offset
  y = raw[:rows*stride].reshape(rows, stride)[:, :buf.width]
  chroma = raw[uv:uv+rows//2*stride].reshape(rows//2, stride//2, 2)[:, :buf.width//2]
  if crop is not None:
    x0, y0, x1, y1 = crop
    y = y[y0:y1, x0:x1]
    chroma = chroma[y0//2:y1//2, x0//2:x1//2]
  return cv2.cvtColorTwoPlane(cv2.resize(y, (width, height)), cv2.resize(chroma, (width//2, height//2)), cv2.COLOR_YUV2BGR_NV12)


def camera_geometry(sm, name, size, frame_id, boot_eof):
  from openpilot.common.transformations.camera import DEVICE_CAMERAS, view_frame_from_device_frame
  from openpilot.common.transformations.orientation import rot_from_euler
  service = 'roadCameraState' if name == 'road' else 'wideRoadCameraState'
  state, calib = sm[service], sm['liveCalibration']
  config = DEVICE_CAMERAS.get((str(sm['deviceState'].deviceType), str(state.sensor)))
  correction = tuple(calib.wideFromDeviceEuler) if name == 'wide' else ()
  if (not all(sm.valid[k] and sm.alive[k] for k in ('deviceState', 'liveCalibration', service))
      or abs(frame_id - state.frameId) > 2 or abs(boot_eof - state.timestampEof) > 120_000_000
      or config is None or calib.calStatus != 'calibrated' or len(calib.height) != 1 or not .5 <= calib.height[0] <= 3
      or len(calib.rpyCalib) != 3 or (name == 'wide' and len(correction) != 3)
      or not all(math.isfinite(v) and abs(v) <= 1 for v in (*calib.rpyCalib, *correction))):
    return None, (), 0.
  lens = config.ecam if name == 'wide' else config.fcam
  if lens.size != size or lens.focal_length <= 0:
    return None, (), 0.
  rotation = rot_from_euler(calib.rpyCalib)
  if correction:
    rotation = rot_from_euler(correction) @ rotation
  return (np.linalg.inv(lens.intrinsics @ view_frame_from_device_frame @ rotation),
          (*calib.rpyCalib, *correction, calib.height[0]), lens.focal_length)


class Lens:
  def __init__(self, name, client, subtypes=None, *, signals=False):
    self.subtypes = subtypes
    self.name, self.client = name, client
    self._reset_motion()
    self.signal_tracker = SignalHeads() if signals else None
    self.previous_frame = self.previous_calibration = None
    self.previous_clocks = None
    self.next_connect = 0.
    self.parking = None  # ParkingWatch

  def _reset_motion(self):
    from openpilot.selfdrive.ui.onroad.scene_flow import CrossingFlow
    from openpilot.selfdrive.ui.onroad.scene_motion import SceneMotion
    self.tracker = SceneMotion()
    self.flow = CrossingFlow()

  def capture(self, sm, occupancy, *, signal_only=False, depth_only=False):
    client = self.client
    if not client.is_connected():
      if time.monotonic() < self.next_connect:
        return None
      self.next_connect = time.monotonic() + 1.
      if not client.connect(False):
        return None
    buf = client.recv(timeout_ms=8)
    if buf is None:
      return None
    frame, boot_eof = int(client.frame_id), int(client.timestamp_eof)
    age = camera_clock() - boot_eof * 1e-9
    if not 0 <= age < .25 or frame == self.previous_frame:
      return None
    # camerad EOF includes suspend. Python carState, livePose and UI use monotonic.
    stamp = time.monotonic() - age
    sm.update(0)
    size = (buf.width, buf.height)
    inverse, calib, focal = camera_geometry(sm, self.name, size, frame, boot_eof)
    ego = None
    cs, pose = sm['carState'], sm['livePose']
    car_fresh = sm.valid['carState'] and sm.alive['carState'] and abs(stamp - sm.logMonoTime['carState']*1e-9) < .15 and cs.canValid
    stopped = car_fresh and not cs.canTimeout and cs.standstill and abs(cs.vEgo) < .1
    if (car_fresh and sm.valid['livePose'] and sm.alive['livePose'] and abs(stamp - sm.logMonoTime['livePose']*1e-9) < .15
        and (cs.gearShifter == 'drive' or (cs.standstill and abs(cs.vEgo) < .1))
        and pose.inputsOK and pose.sensorsOK and pose.posenetOK and pose.angularVelocityDevice.valid):
      ego = cs.vEgo, pose.angularVelocityDevice.z
    if self.name == 'road' and not signal_only:
      if inverse is None:
        occupancy.invalidate()
      elif depth_only or not getattr(occupancy, 'between_detections', False):
        occupancy.offer(buf, stamp, boot_eof, inverse, calib[-1], focal, resized_bgr, frame_id=frame, motion=ego)
    if depth_only:
      return None
    image = resized_bgr(buf, *preview_size(*size))
    ground = self.parking.picture(buf, inverse, calib[-1], self.name, stamp) if self.parking is not None and not signal_only and calib else None
    source = CameraPixels.capture(buf, frame, boot_eof) if not signal_only and self.subtypes and not self.subtypes.disabled else None
    if buf.frame_id != frame:
      return None
    return LensFrame(self.name, frame, boot_eof, stamp, image, size, inverse, calib, focal, ego, source, standstill=stopped, parking=ground)

  def signal_sample(self, frame, sm, occupancy):
    age = camera_clock() - frame.boot_eof*1e-9
    if frame.signal_boxes and .18 <= age < .8:
      latest = self.capture(sm, occupancy, signal_only=True)
      if latest is not None:
        dt = (latest.boot_eof-frame.boot_eof)*1e-9
        if not (0 < dt < .8 and abs(dt-(latest.stamp-frame.stamp)) < .08 and latest.frame > frame.frame
                and latest.size == frame.size and len(latest.calibration) == len(frame.calibration)
                and all(abs(a-b) < .004 for a, b in zip(latest.calibration, frame.calibration, strict=True))):
          return None
        boxes = refreshed_boxes(frame.image, latest.image, frame.signal_boxes)
        latest.signals = self.signal_tracker.update(latest, boxes)
        frame = latest
    if frame.signals:
      return frame.stamp, frame.boot_eof, signal_motion(frame), frame.signals
    return None

  def classify(self, frame, detector):
    previous = self.previous_calibration
    calib = frame.calibration
    clocks_match = True
    if self.previous_clocks is not None:
      last_eof, last_stamp = self.previous_clocks
      elapsed = (frame.boot_eof - last_eof) * 1e-9
      # CLOCK_BOOTTIME advances through suspend. A fresh exposure after wake
      # must not inherit a pre-suspend track even when monotonic hardly moved.
      clocks_match = 0 < elapsed <= .85 and abs(elapsed - (frame.stamp-last_stamp)) <= .08
    discontinuity = not clocks_match or self.previous_frame is None or frame.frame <= self.previous_frame
    calibration_changed = (previous != calib and (not previous or not calib or len(calib) != len(previous) or
                           abs(calib[-1] - previous[-1]) > .025 or any(abs(v-p) > .004 for v,p in zip(calib[:-1], previous[:-1], strict=True))))
    if not previous or not calib or discontinuity or calibration_changed:
      self._reset_motion()
    if self.signal_tracker is not None and (discontinuity or calibration_changed):
      self.signal_tracker = SignalHeads()
    self.previous_frame, self.previous_calibration = frame.frame, calib
    self.previous_clocks = frame.boot_eof, frame.stamp
    objects, placed_boxes, unplaced = [], [], {}
    unscored, pending_bodies = set(), set()
    detect_frame = getattr(detector, 'detect_frame', None)
    detections = detect_frame(frame) if detect_frame else detector.detect(frame.image)
    frame.image_detections = len(detections)
    frame.signal_count = sum(kind == "traffic light" for kind, _ in detections)
    if frame.name == 'road' and frame.inverse is not None and any(kind == 'bus' for kind, _ in detections):
      from openpilot.selfdrive.navigation.bus_signal import boxes
      frame.buses = boxes(detections, lambda box: project(box, frame.size, frame.inverse, calib[-1]))
    if self.signal_tracker is not None:
      frame.signal_boxes = tuple(box for kind, box in detections if kind == 'traffic light')
      frame.signals = self.signal_tracker.update(frame, frame.signal_boxes)
    # A suspended signal has no ground contact. Keep it out of ground object
    # tracking, body classification and the OEM cluster object feed.
    frame.stop_signs = tuple(p for kind, box in detections if kind == 'stop sign' and (p := place_sign(box, frame)) is not None)
    detections = [(kind, box) for kind, box in detections if kind not in ('traffic light', 'stop sign')]
    frame.paint_masks = tuple(box for _, box in detections)
    if self.subtypes is not None:
      detections = self.subtypes.refine(frame, detections, unscored)
      # Accepted body work owns its snapshot. The paired observation only needs
      # the preview and metadata after classification.
      frame.source = None
    slots = getattr(frame, 'body_slots', None)
    for index, (kind, box) in enumerate(detections):
      x, y, w, h = box
      # A clipped foot or peripheral fisheye pixel does not give reliable ground position.
      u, v = x + w/2, y + h
      calibrated = frame.inverse is not None and x >= 0 and x + w <= 1
      if frame.name == 'wide':
        radius = math.hypot((u-.5)*frame.size[0], (v-.5)*frame.size[1])
        calibrated = calibrated and radius <= .6 * frame.focal_length
      point = project(box, frame.size, frame.inverse, calib[-1]) if calibrated else None
      if point:
        if slots is not None and index in slots:
          slots[index] = len(objects)
        if index in unscored:
          pending_bodies.add(len(objects))
        objects.append((kind, *point))
        placed_boxes.append(box)
      else:
        if slots is not None and index in slots:
          slots[index] = kind
        unplaced[kind] = unplaced.get(kind, 0) + 1
    tracks = self.tracker.update(objects, frame.stamp, frame.ego, pending_bodies)
    return self.flow.update(frame, placed_boxes, tracks), unplaced


def combine(observations):
  # Exposures that disagree in time cannot be fused as one moment. Keep the newest.
  newest = max(o[0].boot_eof for o in observations)
  current = sorted((o for o in observations if newest - o[0].boot_eof <= 80_000_000), key=lambda o: o[0].name != 'road')
  primary = current[0][1]
  objects = list(primary)
  secondary_targets = {}
  depth_pairs = []
  unplaced = dict(current[0][2])
  if len(current) == 2:
    from openpilot.selfdrive.ui.onroad.scene_motion import compatible_kind
    _, secondary, image_only = current[1]
    used = set()

    def same_position(candidate, reference):
      kind, distance, lateral, _ = candidate
      k, d, y, _ = reference
      if compatible_kind(k, kind):
        return abs(distance-d) < 1.5+.07*d and abs(lateral-y) < .65+.025*d
      # Overlapping lenses can disagree on car/bus/truck. Only admit a
      # cross-class match at a tightly coincident ground contact.
      return k in ('car', 'truck', 'bus') and kind in ('car', 'truck', 'bus') and abs(distance-d) < .7 and abs(lateral-y) < .35

    for j, item in enumerate(secondary):
      kind, distance, lateral, wide_heading = item
      # One-to-one, compatible duplicates use ROAD's higher angular resolution.
      close = [(math.hypot(distance-ref[1], lateral-ref[2]), i) for i, ref in enumerate(primary) if same_position(item, ref)]
      matches = [m for m in close if m[1] not in used]
      if matches:
        index = min(matches)[1]
        used.add(index)
        if kind == 'van' and len(matches) == 1:
          objects[index] = ('van', *primary[index][1:])
        unique = len(close) == 1 and sum(same_position(other, primary[index]) for other in secondary) == 1
        if unique:
          secondary_targets[j] = index
          from openpilot.selfdrive.ui.onroad.scene_depth import paired_hint
          if index < 24 and (hint := paired_hint(current[0][0], current[1][0], primary[index], item)):
            depth_pairs.append([index, *hint])
        if wide_heading is not None and unique:
          road_heading = primary[index][3]
          if road_heading is None:
            objects[index] = (*objects[index][:3], wide_heading)
          elif math.cos(road_heading - wide_heading) < .5:
            objects[index] = (*objects[index][:3], None)
      else:
        secondary_targets[j] = len(objects)
        objects.append(item)
    unplaced = merge_counts(unplaced, image_only)
  # The oldest contributing observation determines expiry, even when a network call finishes late.
  oldest = min((o[0] for o in current), key=lambda f: f.boot_eof)
  packet = {'frame': oldest.frame, 'eof': round(oldest.stamp*1e9), 'bootEof': oldest.boot_eof,
            'sources': {f.name: [f.frame, f.boot_eof] for f, _, _ in current}, 'objects': objects[:24], 'unplaced': unplaced}
  if depth_pairs:
    packet['depthPairs'] = depth_pairs
  signs = next((s for f, _, _ in current if (s := getattr(f, 'stop_signs', ()))), ())
  if signs:
    packet['stopSigns'] = signs[:4]
  for f, _, _ in current:
    if getattr(f, 'buses', None):
      packet['buses'] = [f.stamp, f.buses]
  requested = [f.name for f, _, _ in current if getattr(f, 'preview_requested', False)]
  if requested:
    packet['previewLenses'] = requested
  packet['signalHeads'] = {f.name: (f.stamp, signal_motion(f), f.signals) for f, _, _ in current if getattr(f, 'signals', ())}
  for f, _, _ in current:
    if getattr(f, 'signal_boxes', ()) and not f.signals:
      _, _, w, h = f.signal_boxes[0]
      packet['unlocatedSignal'] = bool(w*f.size[0] > h*f.size[1])
      break
  packet['lensCounts'] = {f.name: {'placed': len(tracks), 'imageOnly': sum(image_only.values())}
                          for f, tracks, image_only in current}
  if any(getattr(f, 'body_slots', None) for f, _, _ in current):
    refs = []
    for lens_index, (frame, _, _) in enumerate(current):
      slots = []
      for box_index, target in (getattr(frame, 'body_slots', None) or {}).items():
        if lens_index == 1 and type(target) is int:
          target = secondary_targets.get(target)
        if isinstance(target, str) or (type(target) is int and 0 <= target < 24):
          slots.append((box_index, target))
      refs.append((exposure(frame), slots))
    packet['bodyRefs'] = refs
    packet['bodyCounts'] = [group for _, _, group in current]
  return packet


def detector_observation(frame, backend, ground_count):
  from openpilot.cereal import log
  event = log.Event.new_message(logMonoTime=time.monotonic_ns(), valid=True)
  trace = event.init('sceneDetectorFrame')
  trace.lens, trace.frameId, trace.exposureBootNanos = frame.name, frame.frame, frame.boot_eof
  trace.backend = backend
  trace.imageDetections, trace.signalBoxes, trace.groundObjects = frame.image_detections, frame.signal_count, ground_count
  return event


def cluster_observations(packet, now, boot):
  from openpilot.cereal import log
  packet = visible_packet(packet, now, boot).copy()
  event = log.Event.new_message(logMonoTime=packet['eof'], valid=fresh_packet(packet, now, boot))
  scene = event.init('drivingSceneObjects')
  scene.exposureBootNanos = packet['bootEof']
  scene.lenses = [str(lens) for lens in packet.get('sources', ())]
  if event.valid:
    apply_results(packet, now, boot)
    scene.objects = [dict(kind=kind, forward=d, right=y) for kind, d, y, *_ in packet['objects'][:24]
                     if kind in DISPLAY_CLASSES and 1 <= d <= 65 and abs(y) <= 18]
  return event


class SceneCpuBudget:
  def __init__(self, cores, *, compact=True):
    self.cores = tuple(cores)
    self.compact = compact
    self.resume_after = 0.

  def spare(self, usage, sample_time, now):
    return bool(self.cores and max(self.cores) < len(usage) and 0 <= now-sample_time < 1.5
                and sum(100-usage[c] for c in self.cores) > 50)

  def available(self, usage, sample_time, now):
    # hardwared samples CPU at 2 Hz. Check the cores this worker can actually use.
    if not self.cores or max(self.cores) >= len(usage) or not 0 <= now - sample_time < 1.5:
      return False
    # Reserve half a core across this pool for CAN, camera and logging work.
    if sum(100 - usage[c] for c in self.cores) <= 50:
      if self.compact:
        self.resume_after = now + 2.
      return False
    return now >= self.resume_after

  def completed(self, backend, started, finished):
    duration = finished - started
    if self.compact and backend == 'cpu':
      # YOLOX: work a quarter of the time, however fast one exposure is.
      self.resume_after = max(self.resume_after, finished + min(2., 3 * duration))
    elif self.compact and backend == 'efficientdet-cpu' and duration >= .25:
      # One CPU exposure consumed a complete two-camera cycle. Let other
      # processes run before admitting the next lens on a newer load sample.
      self.resume_after = max(self.resume_after, finished + max(.55, min(2., duration)))


class InferencePlace:
  """Run a picture on the C4's fast core 4 while that has time left, else on the small ones as before.

  A small core needs about 0.35 s for a picture, which the budget turns into one look per lens in three seconds. Core 4
  also runs plannerd and radarcan. They are realtime and interrupt this nice 15 work at any point. Both places are
  timed: the fast core is only used while it really is faster.
  """
  CORE = 4
  SPARE = 12        # percent of the core not in use, this work included
  GAIN = .8
  RECHECK = 60.     # s until a place that lost is timed again

  def __init__(self, small, clock=time.monotonic, move=None):
    self.small, self.clock = small, clock
    self.move = move or (lambda cores: os.sched_setaffinity(0, cores))
    self.fast = False
    self.pictures = 0
    self.took = {}

  def choose(self, usage, sample_time, now):
    room = self.CORE < len(usage) and 0 <= now - sample_time < 1.5 and 100 - usage[self.CORE] > self.SPARE
    fast, small = self.took.get(True), self.took.get(False)
    if fast and small and fast[0] >= self.GAIN * small[0] and now - fast[1] < self.RECHECK:
      room = False
    self.fast = bool(room and small and self.pictures >= 2)  # the first one is slower, the second times the small cores

  @contextmanager
  def inference(self):
    fast = self.fast
    if fast:
      try:
        self.move({self.CORE})
      except OSError:  # the core is off
        fast = False
    started = self.clock()
    try:
      yield
    finally:
      finished = self.clock()
      if fast:
        self.move(self.small)
      before = self.took.get(fast)
      took = finished - started
      self.pictures += 1
      if self.pictures == 2:
        before = None
      self.took[fast] = (took if before is None or finished - before[1] >= self.RECHECK else .7 * before[0] + .3 * took, finished)


def main():
  import cv2
  from capnp import KjException
  from msgq.visionipc import VisionIpcClient, VisionStreamType
  from openpilot.cereal import car, messaging
  from openpilot.common.params import Params
  from openpilot.common.quiet_messaging import quiet
  from openpilot.selfdrive.car import kia_cluster_scene
  from openpilot.selfdrive.ui.onroad.scene_junction import JunctionView
  from openpilot.selfdrive.ui.onroad.scene_occupancy import SceneOccupancy
  from openpilot.system.hardware import HARDWARE

  from openpilot.selfdrive.modeld.compute_coordinator import SceneAdmission
  admission = SceneAdmission()
  os.nice(15)
  available_cores = os.sched_getaffinity(0)
  cores = available_cores & {0, 1, 2, 3}
  if cores:
    os.sched_setaffinity(0, cores)
  cv2.setNumThreads(1)
  device_type = HARDWARE.get_device_type()
  compact = device_type == 'mici'
  budget = SceneCpuBudget(cores or os.sched_getaffinity(0), compact=compact) if device_type in ('tizi', 'mici') else None
  detector, subtypes, junction, occupancy = create_detector(compact=compact), AsyncBodies(), JunctionView(), SceneOccupancy(idle_cores=available_cores if compact else ())
  place = InferencePlace(cores) if compact and cores and InferencePlace.CORE in available_cores else None
  if hasattr(detector, 'place'):
    detector.place = place
  services = ['liveCalibration', 'deviceState', 'roadCameraState', 'wideRoadCameraState',
              'carState', 'livePose', 'gpsLocation', 'gpsLocationExternal']
  watch_model = compact
  next_gpu_check = 0.
  sm = quiet(messaging.SubMaster, services + (['modelV2'] if watch_model else []))
  detector_pub = messaging.PubMaster(["sceneDetectorFrame"])
  display_pub, params, next_cluster_check = None, Params(), 0.
  lenses = [Lens(name, VisionIpcClient('camerad', stream, True), subtypes, signals=True)
            for name, stream in (('road', VisionStreamType.VISION_STREAM_ROAD), ('wide', VisionStreamType.VISION_STREAM_WIDE_ROAD))]
  from openpilot.selfdrive.ui.onroad.scene_parking import ParkingWatch
  parking = ParkingWatch()
  for lens in lenses:
    lens.parking = parking
  temporary = PACKET.with_suffix('.tmp')
  previous_pair = None
  next_lens = 0
  signal_samples = {}
  preview = None
  while True:
    started = time.monotonic()
    # C3X has no scene paint subscription. Subscribe only once an external
    # model is running; the model messages themselves must also confirm it.
    if device_type == 'tizi' and cores and not watch_model and started >= next_gpu_check:
      next_gpu_check = started + 1.
      if params.get_bool('UsbGpuActive'):
        sm = quiet(messaging.SubMaster, services + ['modelV2'])
        watch_model = True
    if started >= next_cluster_check:
      # CarParams is cleared before each drive and written after fingerprinting.
      next_cluster_check = started + 1.
      cp_bytes = params.get('CarParams')
      if cp_bytes:
        try:
          with car.CarParams.from_bytes(cp_bytes) as cp:
            if kia_cluster_scene.enabled(cp, params):
              display_pub = messaging.PubMaster(['drivingSceneObjects'])
          next_cluster_check = math.inf
        except KjException:
          pass
    occupancy.poll(started)
    sm.update(0)
    parking.tick(sm, time.monotonic())
    if compact and occupancy.enabled:
      sm.update(0)
      primary = sm['modelV2'] if sm.valid['modelV2'] and sm.alive['modelV2'] else None
      occupancy.admitted = admission.update(time.monotonic(), sm.logMonoTime['modelV2'] * 1e-9, primary)
      if not occupancy.admitted:
        occupancy.invalidate()
    # A slow detector already has a cooldown. Sample a new ROAD frame in
    # that quiet interval instead of competing for CPU on the same image.
    if (compact and occupancy.between_detections and occupancy.enabled and occupancy.admitted
        and occupancy.job is None and started >= occupancy.next_frame
        and budget is not None and budget.resume_after > started
        and sm.valid['deviceState'] and budget.spare(sm['deviceState'].cpuUsagePercent,
                                                   sm.logMonoTime['deviceState'] * 1e-9, time.monotonic())):
      lenses[0].capture(sm, occupancy, depth_only=True)
    observations = []
    paired_wide = None
    backends = {}
    for _ in lenses:
      if (compact and occupancy.between_detections and occupancy.enabled and occupancy.admitted
          and occupancy.job is not None and not occupancy.job.done() and started < occupancy.yield_until):
        break
      if budget is not None:
        sm.update(0)
        if preview is not None and preview.pool is not None:
          preview.tick(sm)
        if not sm.valid['deviceState'] or not budget.available(sm['deviceState'].cpuUsagePercent,
                                                              sm.logMonoTime['deviceState'] * 1e-9, time.monotonic()):
          break
      lens = lenses[next_lens]
      next_lens = (next_lens + 1) % len(lenses)
      # Only a newly admitted depth job gets a simultaneous WIDE snapshot. Never carry it into the next cycle.
      job = occupancy.job
      if paired_wide is not None and lens.name == 'wide' and 0 <= camera_clock() - paired_wide.boot_eof*1e-9 < .20:
        frame = paired_wide
      else:
        frame = lens.capture(sm, occupancy)
      if frame is None:
        continue
      if frame.parking is not None:
        parking.observe(frame.parking, frame.stamp, time.monotonic())
        frame.parking = None
      if camera_clock() - frame.boot_eof * 1e-9 >= .65:
        del frame
        continue
      if compact and not observations and frame.name == 'road' and occupancy.job is not job:
        paired_wide = lenses[1].capture(sm, occupancy)
      paint_model = sm['modelV2'] if compact and frame.name == 'road' and sm.valid['modelV2'] and sm.alive['modelV2'] else None
      if (watch_model and cores and sm.valid['modelV2'] and sm.alive['modelV2']
          and sm['modelV2'].visionCompute == 'usbGpu' and sm['modelV2'].actionModelSource == 'usbGpu'):
        if preview is None:
          from openpilot.selfdrive.ui.onroad.scene_yolo_preview import Preview
          preview = Preview(cores, c4=compact)
        preview.tick(sm, frame)
      inference_start = time.monotonic()
      if place is not None:
        place.choose(sm['deviceState'].cpuUsagePercent, sm.logMonoTime['deviceState'] * 1e-9, inference_start)
      tracks, unplaced = lens.classify(frame, detector)
      if frame.preview_requested:
        sm.update(0)
        preview.tick(sm)
      observations.append((frame, tracks, unplaced))
      backends[frame.name] = getattr(detector, 'last_backend', 'unknown')
      if budget is not None:
        finished = time.monotonic()
        budget.completed(backends[frame.name], inference_start, finished)
        if compact:
          occupancy.between_detections = budget.resume_after > finished
      detector_pub.send('sceneDetectorFrame', detector_observation(frame, backends[frame.name], len(tracks)))
      packet = combine(observations)
      packet['detectorBackends'] = {name: backends[name] for name in packet['sources']}
      if compact:
        sample = lens.signal_sample(frame, sm, occupancy)
        if sample:
          signal_samples[lens.name] = sample
        else:
          signal_samples.pop(lens.name, None)
        packet['signalSamples'] = signal_samples.copy()
      if camera_clock() - packet['bootEof'] * 1e-9 >= .65 and not signal_sources(packet, time.monotonic(), camera_clock()):
        continue
      try:
        packet['junction'] = junction.update(sm, packet['eof']*1e-9)
      except (OSError, RuntimeError, ValueError, OverflowError):
        packet['junction'] = []
      # Keep the last complete pair visible during the gap between the two inferences.
      # If it expires mid-inference, the reader can immediately switch to the fresh single lens.
      if len(packet['sources']) == 2:
        previous_pair = packet
      elif len(observations) == 1 and previous_pair and fresh_packet(previous_pair, time.monotonic(), camera_clock()):
        packet['previousPair'] = previous_pair
      else:
        previous_pair = None
      temporary.write_text(json.dumps(packet))
      temporary.replace(PACKET)
      if display_pub is not None and fresh_packet(packet, time.monotonic(), camera_clock()):
        display_pub.send('drivingSceneObjects', cluster_observations(packet, time.monotonic(), camera_clock()))
      if paint_model is not None:
        from openpilot.selfdrive.ui.onroad.scene_road_paint import publish_paint
        publish_paint(frame, paint_model, frame.paint_masks)
    # Fixed round robin also avoids consecutive inferences from the same lens.
    time.sleep(max(.025, .25 - (time.monotonic()-started)))


if __name__ == '__main__':
  main()
