"""Read-only sampling of calibrated modelV2 lane lines on a single exposure's 2D road-marking mask."""

from collections import Counter
from dataclasses import dataclass
import math
from pathlib import Path
import re

import numpy as np

from openpilot.common.transformations.camera import DEVICE_CAMERAS, view_frame_from_device_frame
from openpilot.common.transformations.orientation import rot_from_euler


PAINT_CLASSES = ('background', 'double_yellow', 'double_white', 'dashed_white', 'red_yellow_curb', 'gore_area', 'stop_line')


@dataclass(frozen=True)
class Exposure:
  recording: str
  lens: str
  frame_id: int
  eof_ns: int
  source_size: tuple[int, int]


@dataclass(frozen=True)
class MaskGeometry:
  # Both rectangles are half-open pixel-edge coordinates, in source and output spaces respectively.
  roi: tuple[int, int, int, int]
  grid_size: tuple[int, int]
  content_roi: tuple[int, int, int, int]

  def valid(self, size):
    def inside(bounds, dims):
      if len(bounds) != 4 or len(dims) != 2:
        return False
      l, t, r, b = bounds
      return all(type(v) is int for v in (*bounds, *dims)) and 0 <= l < r <= dims[0] and 0 <= t < b <= dims[1]

    return inside(self.roi, size) and inside(self.content_roi, self.grid_size)

  def cell(self, u, v):
    # Calibration uses pixel centers numbered from zero. Resizing/cropping uses pixel edges.
    x, y = u + 0.5, v + 0.5
    l, t, r, b = self.roi
    if not (l <= x < r and t <= y < b):
      return None
    cl, ct, cr, cb = self.content_roi
    return math.floor(cl + (x - l) * (cr - cl) / (r - l)), math.floor(ct + (y - t) * (cb - ct) / (b - t))


@dataclass(frozen=True)
class PaintMask:
  exposure: Exposure
  geometry: MaskGeometry
  labels: tuple[str, ...]  # In the artifact's output channel order.
  label_ids: np.ndarray  # 255 means unknown.
  confidence: np.ndarray  # Probability of the winning class; NaN means unknown.
  model_sha256: str | None = None
  output_name: str | None = None

  @classmethod
  def from_npz(cls, path, ready_event, *, expected_rlog_digest=None):
    """Require the matching ready event; incomplete and late exports cannot supply a label."""
    if (
      ready_event.get('status') != 'ready'
      or ready_event.get('task') != 'paint'
      or ready_event.get('mask') != Path(path).name
      or ready_event.get('backend') != 'snpe-dsp'
    ):
      raise ValueError('expected a ready segmentation result for this NPZ')
    with np.load(path, allow_pickle=False) as data:
      if expected_rlog_digest is not None and (
        ready_event.get('rlog_set_sha256') != expected_rlog_digest
        or 'rlog_set_sha256' not in data
        or data['rlog_set_sha256'].item() != expected_rlog_digest
      ):
        raise ValueError('mask or ready event belongs to different or unidentified rlogs')
      fields = ('recording', 'camera', 'source_frame_id', 'source_eof_ns', 'model_sha256', 'output_name')
      if any(data[k].item() != ready_event.get(k) for k in fields):
        raise ValueError('mask and ready event provenance differ')
      digest = data['model_sha256'].item()
      name = data['output_name'].item()
      if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest) or not isinstance(name, str) or not name:
        raise ValueError('missing segmentation artifact or tensor identity')
      exposure = Exposure(
        str(data['recording'].item()),
        str(data['camera'].item()),
        int(data['source_frame_id'].item()),
        int(data['source_eof_ns'].item()),
        tuple(data['source_size'].tolist()),
      )
      ids = data['label_ids']
      h, w = ids.shape
      geometry = MaskGeometry(tuple(data['roi'].tolist()), (w, h), tuple(data['content_roi'].tolist()))
      return cls(exposure, geometry, tuple(data['labels'].tolist()), ids, data['confidence'], digest, name)


def projection_for(exposure, model, car_camera, calibration, device):
  """Return the native lens projection and reason. The four inputs are cereal Event readers."""
  lens = exposure.lens
  if lens not in ('road', 'wide') or not exposure.recording or exposure.frame_id < 0 or exposure.eof_ns <= 0:
    return None, 'invalid_exposure'
  cam_svc = 'roadCameraState' if lens == 'road' else 'wideRoadCameraState'
  services = ((model, 'modelV2'), (car_camera, cam_svc), (calibration, 'liveCalibration'), (device, 'deviceState'))
  if any(e is None or e.which() != name or not e.valid for e, name in services):
    return None, 'missing_or_invalid_event'
  cam = getattr(car_camera, cam_svc)
  m = model.modelV2
  camera_inputs = str(m.visionCameraInputs)
  extra_wide = lens == 'wide' and camera_inputs == 'roadWide'
  src_frame = m.frameIdExtra if extra_wide else m.frameId
  # modelV2.timestampEof is the main exposure. Dual-camera hardware provides a separate wide frame ID.
  if (
    camera_inputs not in (lens, 'roadWide')
    or src_frame != exposure.frame_id
    or cam.frameId != exposure.frame_id
    or cam.timestampEof != exposure.eof_ns
    or m.timestampEof <= 0
    or abs(m.timestampEof - exposure.eof_ns) > (20_000_000 if extra_wide else 0)
  ):
    return None, 'exposure_mismatch'
  if (
    abs(model.logMonoTime - car_camera.logMonoTime) > 300_000_000
    or not 0 <= car_camera.logMonoTime - calibration.logMonoTime <= 5_000_000_000
    or not 0 <= car_camera.logMonoTime - device.logMonoTime <= 3_000_000_000
  ):
    return None, 'stale_metadata'
  calib = calibration.liveCalibration
  cfg = DEVICE_CAMERAS.get((str(device.deviceState.deviceType), str(cam.sensor)))
  if cfg is None:
    return None, 'unknown_camera'
  camera = cfg.fcam if lens == 'road' else cfg.ecam
  angles = [calib.rpyCalib]
  if lens == 'wide':
    angles.append(calib.wideFromDeviceEuler)
  if (
    str(calib.calStatus) != 'calibrated'
    or camera.size != exposure.source_size
    or camera.focal_length <= 0
    or any(len(a) != 3 or not all(math.isfinite(v) and abs(v) <= 1 for v in a) for a in angles)
  ):
    return None, 'invalid_calibration'
  rot = rot_from_euler(angles[0])
  if lens == 'wide':
    rot = rot_from_euler(angles[1]) @ rot
  # modelV2 lane z already includes the ground's distance below the camera. No additional height offset.
  return camera.intrinsics @ view_frame_from_device_frame @ rot, None


def sample_lane_surface(exposure, geometry, model, car_camera, calibration, device, mask=None, *, min_lane_prob=0.5, min_pixel_conf=0.6):
  """Accept only events from the caller's exposure recording. Missing masks permit geometry-only diagnostics."""
  result = {
    'frame_id': exposure.frame_id,
    'eof_ns': exposure.eof_ns,
    'recording': exposure.recording,
    'lens': exposure.lens,
    'reason': None,
    'mask_reason': None,
    'mask_model_sha256': None,
    'mask_output_name': None,
    'lanes': [],
  }
  if not all(math.isfinite(v) and 0 <= v <= 1 for v in (min_lane_prob, min_pixel_conf)):
    raise ValueError('invalid probability threshold')
  if not geometry.valid(exposure.source_size):
    result['reason'] = 'invalid_mask_geometry'
    return result
  mat, reason = projection_for(exposure, model, car_camera, calibration, device)
  if reason:
    result['reason'] = reason
    return result
  m = model.modelV2
  if len(m.laneLines) != 4 or len(m.laneLineProbs) != 4:
    result['reason'] = 'missing_model_lanes'
    return result
  w, h = exposure.source_size
  gw, gh = geometry.grid_size
  if mask is None:
    result['mask_reason'] = 'no_mask'
  elif mask.exposure != exposure or mask.geometry != geometry:
    result['mask_reason'] = 'mask_exposure_or_geometry_mismatch'
  elif (
    len(mask.labels) != len(PAINT_CLASSES)
    or set(mask.labels) != set(PAINT_CLASSES)
    or mask.label_ids.shape != (gh, gw)
    or mask.confidence.shape != (gh, gw)
    or mask.label_ids.dtype.kind not in 'ui'
    or mask.confidence.dtype.kind != 'f'
  ):
    result['mask_reason'] = 'invalid_mask_contract'
  else:
    result.update(mask_model_sha256=mask.model_sha256, mask_output_name=mask.output_name)

  for i, (line, prob) in enumerate(zip(m.laneLines, m.laneLineProbs, strict=True)):
    counts = Counter()
    labels = Counter()
    seen = set()
    samples = []
    valid_lane = math.isfinite(prob) and min_lane_prob <= prob <= 1
    if len(line.x) == len(line.y) == len(line.z) == 33:
      for j, xyz in enumerate(zip(line.x, line.y, line.z, strict=True)):
        if not all(math.isfinite(v) for v in xyz) or xyz[0] <= 0:
          counts['invalid_or_behind'] += 1
          continue
        uvz = mat @ xyz
        if uvz[2] <= 0 or not np.isfinite(uvz).all():
          counts['invalid_or_behind'] += 1
          continue
        u, v = uvz[:2] / uvz[2]
        if not (-0.5 <= u < w - 0.5 and -0.5 <= v < h - 0.5):
          counts['outside_camera'] += 1
          continue
        counts['in_camera'] += 1
        cell = geometry.cell(u, v)
        if cell is None:
          counts['outside_roi'] += 1
          continue
        counts['in_roi'] += 1
        if cell in seen:
          continue
        seen.add(cell)
        name = None
        if valid_lane and result['mask_reason'] is None:
          x, y = cell
          k = int(mask.label_ids[y, x])
          p = float(mask.confidence[y, x])
          if 0 <= k < len(mask.labels) and min_pixel_conf <= p <= 1:
            name = mask.labels[k]
            labels[name] += 1
        samples.append({'point': j, 'xy': cell, 'label': name})
    else:
      counts['malformed_lane'] = 1
    supported = sum(labels.values())
    # Unknown cells remain in the denominator: one confident pixel cannot outvote missing evidence.
    support = {name: n / len(seen) for name, n in labels.items()}
    top = max(labels, key=labels.get) if labels else None
    accepted = top if len(seen) >= 3 and top not in (None, 'background') and support[top] >= 0.60 else None
    result['lanes'].append(
      {
        'index': i,
        'probability': float(prob) if math.isfinite(prob) else None,
        'counts': dict(counts),
        'lane_confident': valid_lane,
        'unique_cells': len(seen),
        'labeled': supported,
        'unknown': len(seen) - supported,
        'labeled_fraction': supported / len(seen) if seen else None,
        'unknown_fraction': (len(seen) - supported) / len(seen) if seen else None,
        'labels': dict(labels),
        'label_support': support,
        'supported_class': accepted,
        'samples': samples,
      }
    )
  return result
