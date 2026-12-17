"""Display geometry only. Mirror lane_change_path.js in Carrot Vision."""
import numpy as np


def _smooth(t):
  # The first two derivatives vanish at both ends of the transition.
  return t*t*t*(10 + t*(6*t - 15))


def _line(line):
  x, y = np.asarray(line.x), np.asarray(line.y)
  if (len(x) < 2 or x.shape != y.shape or x[0] > 3 or x[-1] < 25 or
      not np.isfinite(x).all() or not np.isfinite(y).all() or not (np.diff(x) > 0).all()):
    return None
  return x, y


class LaneChangePath:
  """Follow one physical target lane across lane-line slot changes, never across sessions."""
  def __init__(self):
    self.side = 0
    self.frame = self.start = self.finish = None
    self.center = self.matched = None

  def ribbon(self, model, points):
    y = points[:, 1]
    display = self.lateral(model, points[:, 0], y)
    if display is y:
      return points
    result = points.copy()
    result[:, 1] = display
    return result

  def lateral(self, model, x, y):
    meta = getattr(model, 'meta', None)
    phase = str(getattr(meta, 'laneChangeState', 'off'))
    direction = str(getattr(meta, 'laneChangeDirection', 'none'))
    side = -1 if direction in ('left', '1') else 1 if direction in ('right', '2') else 0
    finishing = phase in ('laneChangeFinishing', '3')
    if not side or not (finishing or phase in ('laneChangeStarting', '2')):
      self.side = 0
      self.frame = getattr(model, 'frameId', None)
      return y

    frame = getattr(model, 'frameId', None)
    if side != self.side or (frame is not None and self.frame is not None and not 0 <= frame-self.frame <= 20):
      self.center = self.start = self.finish = self.matched = None
      if not self.side and self.frame is not None and frame is not None and 0 < frame-self.frame <= 20:
        self.start = frame
    self.side, self.frame = side, frame
    if not finishing:
      self.finish = None
    elif self.finish is None:
      self.finish = frame

    lines = getattr(model, 'laneLines', ())
    if len(lines) < 4 or len(x) < 3 or len(x) != len(y):
      return y
    forward = np.asarray(x)
    source = np.asarray(y)
    if not np.isfinite(forward).all() or not np.isfinite(source).all() or (np.diff(forward) < 0).any():
      return y

    # FRD is right-positive. The separating stripe changes slots as ego crosses.
    # Match in metres at the nose rather than adding another lane width.
    near = [float(lines[i].y[0]) if len(lines[i].y) else np.nan for i in range(4)]
    adjacent = 0 if side < 0 else 2
    inner = (near[1] + near[2]) / 2
    outer = (near[adjacent] + near[adjacent+1]) / 2
    if self.center is None:
      use_inner = finishing or side*inner > .8
    else:
      use_inner = abs(inner-self.center) < abs(outer-self.center)
    index = 1 if use_inner else adjacent
    center = inner if use_inner else outer
    probs, stds = getattr(model, 'laneLineProbs', ()), getattr(model, 'laneLineStds', ())
    # For a brief slot reassignment retain just the lateral offset, never old
    # geometry. Current inner lines still supply curvature and width.
    swapping = (self.matched is not None and frame is not None and frame-self.matched <= 3 and
                .8 < side*self.center < 2.6 and abs(center-self.center) > .6 and
                len(stds) > 2 and stds[1] > .7 and stds[2] > .7)
    if swapping:
      index, center = 1, self.center
    if (not np.isfinite(center) or abs(center) > 5 or
        (self.center is not None and abs(center-self.center) > 1.5)):
      return y

    pair = []
    for i in (index, index+1):
      # Lane probabilities are deliberately suppressed mid-change. A precise
      # current-frame estimate is usable even then, never a stale polyline.
      if not ((i < len(probs) and .3 < probs[i] <= 1) or (i < len(stds) and 0 < stds[i] <= .5)):
        return y
      line = _line(lines[i])
      if line is None:
        return y
      pair.append(line)
    left, right = pair
    end = min(100., left[0][-1], right[0][-1], forward[-1])
    if end < 12:
      return y
    anchors = [3., min(15., end), min(30., end)]
    widths = np.interp(anchors, *right) - np.interp(anchors, *left)
    if (widths < 2.4).any() or (widths > 4.8).any():
      return y
    offset = center - inner if swapping else 0.
    edge_index = 0 if side < 0 else 1
    edges, edge_stds = getattr(model, 'roadEdges', ()), getattr(model, 'roadEdgeStds', ())
    if edge_index < min(len(edges), len(edge_stds)) and 0 <= edge_stds[edge_index] < .5:
      edge = _line(edges[edge_index])
      if edge is not None:
        checks = [3., min(25., end)]
        mid = (np.interp(checks, *left) + np.interp(checks, *right)) * .5 + offset
        if (side*(np.interp(checks, *edge) - mid) < .9).any():
          return y
    self.center = center
    if not swapping:
      self.matched = frame
    gain = 1.
    if frame is not None and self.start is not None:
      gain = _smooth(min(1., (frame-self.start+1)/12))
    if frame is not None and self.finish is not None:
      gain *= 1 - _smooth(min(1., (frame-self.finish)/16))
    if gain <= 0:
      return y

    # Blend into the measured centre, including its bend. Never add a second
    # lateral shift if the planner already supplied a lane-change trajectory.
    distance = np.minimum(forward, end)
    target = (np.interp(distance, *left) + np.interp(distance, *right)) * .5 + offset
    correction = target - np.interp(distance, forward, source)
    t = np.clip((distance - 2.) / (19. + 3.5*abs(center)), 0., 1.)
    return source + gain * _smooth(t) * correction
