"""Visible ground paint along fresh model lane and road-edge observations, for the C4 display."""

import json
from pathlib import Path

import numpy as np

from openpilot.selfdrive.ui.onroad.scene_occupancy import camera_clock

PACKET = Path('/dev/shm/driving-scene-paint.json')
WHITE, YELLOW, RED = 0xF4F5F2, 0xFFCD42, 0xE65052
FORWARD = np.arange(4., 30.1, .5)
OFFSETS = np.arange(-9, 10) * .075


def observed_paint(frame, model, boxes=()):
  """Sample narrow, locally contrasting bands on the calibrated ROAD ground plane."""
  import cv2

  if frame.name != 'road' or frame.inverse is None or not frame.calibration:
    return []
  if not model.timestampEof or abs(frame.boot_eof - model.timestampEof) > 150_000_000:
    return []
  camera = np.linalg.inv(frame.inverse)
  ih, iw = frame.image.shape[:2]
  camera = np.diag((iw / frame.size[0], ih / frame.size[1], 1.)) @ camera
  guides = [(i, line) for i, (line, p) in enumerate(zip(model.laneLines, model.laneLineProbs)) if i < 4 and p > .5]
  guides += [(4+i, edge) for i, (edge, std) in enumerate(zip(model.roadEdges, model.roadEdgeStds)) if i < 2 and 0 <= std < .5]
  strokes = []
  for index, line in guides:
    z, x = np.array(line.x), np.array(line.y)
    if len(z) < 2 or z.shape != x.shape or not np.isfinite([z, x]).all() or not (np.diff(z) > 0).all():
      continue
    base = np.interp(FORWARD, z, x)
    side = base[:, None] + OFFSETS
    pixel = (camera[:, 0, None, None] * FORWARD[:, None] + camera[:, 1, None, None] * side
             + camera[:, 2, None, None] * frame.calibration[-1])
    u, v = np.rint(pixel[:2] / np.maximum(pixel[2], .01)).astype(int)
    valid = ((pixel[2] > 0) & (u >= 0) & (u < iw) & (v >= 0) & (v < ih * .98)
             & (FORWARD[:, None] >= z[0]) & (FORWARD[:, None] <= z[-1]) & (abs(side) <= 18))
    # A ray through a foreground vehicle cannot establish visible paint on the
    # ground behind it. Include unplaced image boxes as well as model leads.
    for lead in model.leadsV3:
      if lead.prob > .5 and len(lead.x) and len(lead.y) and 1 < lead.x[0] < FORWARD[-1]+1:
        ratio = FORWARD[:, None] / lead.x[0]
        valid &= (FORWARD[:, None] < lead.x[0]-1) | (abs(side - lead.y[0]*ratio) > 1.5*ratio)
    for bx, by, bw, bh in boxes:
      valid &= ~((u >= (bx-.01)*iw) & (u <= (bx+bw+.01)*iw) & (v >= (by-.01)*ih) & (v <= (by+bh+.01)*ih))
    b, g, r = frame.image[v.clip(0, ih-1), u.clip(0, iw-1)].astype(np.int16).transpose(2, 0, 1)
    value = np.maximum.reduce([r, g, b])
    masks = ((RED, (r > 85) & (r-g > 35) & (r-b > 35)),
             (YELLOW, (np.minimum(r, g) > 95) & (np.minimum(r, g)-b > 36) & (r >= g-12)),
             (WHITE, (value > 145) & (value-np.minimum.reduce([r, g, b]) < 35)))
    for color, mask in masks:
      if color == RED and index < 4:
        continue  # Use a measured road edge as support for red roadside paint.
      # Both flanks must be visible and outside the narrow stripe. White also
      # needs brightness contrast, to reject uniformly pale pavement.
      center = mask[:, 3:-3] & valid[:, 3:-3] & valid[:, :-6] & valid[:, 6:] & ~mask[:, :-6] & ~mask[:, 6:]
      if color == WHITE:
        center &= value[:, 3:-3] >= np.maximum(value[:, :-6], value[:, 6:]) + 25
      if not center.any():
        continue
      count, groups, stats, _ = cv2.connectedComponentsWithStats(center.astype(np.uint8), connectivity=8)
      for group in range(1, count):
        start, length = stats[group, cv2.CC_STAT_TOP], stats[group, cv2.CC_STAT_HEIGHT]
        if length < 4:
          continue
        rows, cols = np.nonzero(groups[start:start+length] == group)
        if np.ptp(v[start+rows, cols+3]) < max(8., ih * .027):
          continue  # Isolated lights can look long when projected near the horizon.
        widths = np.bincount(rows, minlength=length)
        if (widths > 5).any():
          continue
        mids = np.bincount(rows, weights=OFFSETS[cols + 3], minlength=length) / widths
        indices = list(range(0, length-1, 3)) + [length-1]
        points = [(float(FORWARD[start+j]), round(float(base[start+j]+mids[j]), 2)) for j in indices]
        strokes.append((index, color, points))
  return strokes[:32]


def publish_paint(frame, model, boxes):
  strokes = observed_paint(frame, model, boxes)
  tmp = PACKET.with_suffix('.tmp')
  try:
    tmp.write_text(json.dumps([frame.boot_eof, strokes]))
    tmp.replace(PACKET)
  except OSError:
    pass  # An unavailable optional display packet must not stop object delivery.


def read_paint():
  try:
    with PACKET.open('rb') as f:
      eof, strokes = json.loads(f.read(32768))
    if type(eof) is not int or eof <= 0:
      return 0, ()
    lines = tuple((idx, color, tuple((z, x) for z, x in points)) for idx, color, points in strokes[:32]
                  if type(idx) is int and idx in range(6) and type(color) is int and color in (WHITE, YELLOW, RED)
                  and 2 <= len(points) <= len(FORWARD) and all(4 <= z <= 30 and abs(x) <= 18 for z, x in points))
    return eof, lines
  except (OSError, ValueError, TypeError, OverflowError):
    return 0, ()


def current_paint(packet, model_eof):
  eof, strokes = packet
  return strokes if strokes and model_eof and abs(eof-model_eof) <= 200_000_000 and 0 <= camera_clock()-eof*1e-9 < .5 else ()
