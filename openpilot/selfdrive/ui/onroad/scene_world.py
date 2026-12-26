"""Draws the map prepared by sceneworldd underneath the native 3D scene. Display only.

Neighbors of one color go to raylib as one triangle strip. The motion between fixes and the alignment with the lanes are those of the cockpit's osm_world.js.
"""
import json
import math
from pathlib import Path

import numpy as np
import pyray as rl

from openpilot.selfdrive.navigation.scene_pose import snapshot
from openpilot.selfdrive.navigation.scene_world import DEGREE, LAYERS
from openpilot.selfdrive.ui.onroad.scene_tunnel import locate

FAR = 150.0                      # m ahead
SIDE = 95.0
BINS = (30.0, 60.0, 95.0)        # m, from there on one shade closer to the haze
HAZE = (0.0, 0.28, 0.55, 0.8)
CLEAR = 6.0                      # m around the car without buildings, a fix is not that good
PATH = 3.5                       # m beside the planned path
NIGHT = {'haze': 0x0F1114, 'water': 0x1B2C3B, 'green': 0x20271F, 'curb': 0x5E6369, 'road': 0x1D2024, 'wall': 0x4B4F55, 'side': 0x33363B}
DAY = {'haze': 0xC2D3DC, 'water': 0x5C94BE, 'green': 0x6E9676, 'curb': 0xA6B5BF, 'road': 0x55656F, 'wall': 0xB4C2CC, 'side': 0x9BABB8}


def turn(angle):
  return math.atan2(math.sin(angle), math.cos(angle))


def mix(a, b, k):
  return rl.Color(*(round((a >> s & 255) * (1 - k) + (b >> s & 255) * k) for s in (16, 8, 0)), 255)


class Pose:
  """Moves with the car between fixes and eases onto each new one."""
  def __init__(self):
    self.view = None   # lat, lon, heading
    self.at = 0.0
    self.estimated = False   # without a fix at the moment

  @staticmethod
  def _ahead(view, distance, heading, turned=0.0):
    middle = heading + turned / 2
    return (view[0] + math.cos(middle) * distance / DEGREE,
            view[1] + math.sin(middle) * distance / (DEGREE * math.cos(math.radians(view[0]))), heading + turned)

  def step(self, pose, now):
    fix = snapshot(pose, now)
    self.estimated = fix is not None and fix['estimated']
    if fix is None:
      self.view = None
      return None
    want = self._ahead((fix['lat'], fix['lon']), fix['speed'] * fix['age'], fix['heading'])
    dt, self.at = min(max(now - self.at, 0.0), .2), now
    if self.view is not None:
      moved = self._ahead(self.view, fix['speed'] * dt, self.view[2], fix['yawRate'] * dt)
      north, east = (want[0] - moved[0]) * DEGREE, (want[1] - moved[1]) * DEGREE * math.cos(math.radians(want[0]))
      if math.hypot(north, east) <= 15:
        k = 1 - math.exp(-dt / .5)
        self.view = (moved[0] + (want[0] - moved[0]) * k, moved[1] + (want[1] - moved[1]) * k,
                     moved[2] + turn(want[2] - moved[2]) * (1 - math.exp(-dt / .35)))
        return self.view
    self.view = want
    return want


def outer_lanes(model):
  """Leftmost and rightmost lane line just ahead, metres to the right."""
  near = [float(np.interp(8., line.x, line.y)) for line, prob in zip(model.laneLines, model.laneLineProbs, strict=False) if prob >= .5 and len(line.x) > 1]
  return (min(near), max(near)) if len(near) > 1 else None


def road_shift(ends, half, lanes=None):
  """Smallest sideways move that puts the car inside the nearest road running its way. ends: (n, 2, 2) forward / right"""
  a, b = ends[:, 0], ends[:, 1]
  along = b[:, 0] - a[:, 0]
  use = ((a[:, 0] <= 0) != (b[:, 0] <= 0)) & (np.abs(along) >= .93 * np.hypot(along, b[:, 1] - a[:, 1]))
  if not use.any():
    return 0.0
  a, b, half, along = a[use], b[use], half[use], along[use]
  y = a[:, 1] - (b[:, 1] - a[:, 1]) * a[:, 0] / along
  room = np.maximum(half - 1.33, 0)
  low, high = -room, room
  if lanes is not None:
    low, high = np.maximum(low, lanes[1] - half), np.minimum(high, lanes[0] + half)
    middle = np.clip((low + high) / 2, -room, room)
    low, high = np.where(low > high, middle, low), np.where(low > high, middle, high)
  move = np.clip(y, low, high) - y
  best = float(move[np.argmin(np.abs(move))])
  return best if abs(best) < 12 else 0.0


def clip_near(quads, near):
  """Corners as (x, z, h). Quads reaching behind the near plane are cut, those behind it dropped."""
  behind = quads[:, :, 1] < near
  whole = ~behind.any(axis=1)
  cut = []
  for i in np.flatnonzero(~whole & ~behind.all(axis=1)):
    points, a = [], quads[i, -1]
    for b in quads[i]:
      if (a[1] < near) != (b[1] < near):
        points.append(a + (near - a[1]) / (b[1] - a[1]) * (b - a))
      if b[1] >= near:
        points.append(b)
      a = b
    for k in range(1, len(points) - 1, 2):
      cut.append((i, (points[0], points[k], points[k + 1], points[min(k + 2, len(points) - 1)])))
  index = np.flatnonzero(whole)
  if not cut:
    return quads[index], index
  return np.concatenate((quads[index], np.array([q for _, q in cut], dtype=quads.dtype))), np.r_[index, [i for i, _ in cut]]


def strip(screen):
  """(n, 4, 2) corners around each quad as one strip: six points a quad, joined by triangles without area."""
  points = np.empty((len(screen), 6, 2), dtype=np.float32)
  points[:, :5] = screen[:, (0, 1, 3, 2, 2)]
  points[:-1, 5] = screen[1:, 0]
  points[-1:, 5] = screen[-1:, 2]
  return points.reshape(-1, 2)


def palette(colors):
  """The shades from near to far, all layers one after the other, then the walls and their sides."""
  names = [layer.replace('bridge_', '').replace('bridge', 'road') for layer in LAYERS] + ['wall', 'side']
  return [mix(colors[name], colors['haze'], k) for name in names for k in HAZE]


NIGHT_COLORS, DAY_COLORS = palette(NIGHT), palette(DAY)


class WorldView:
  def __init__(self, world=None, pose=None):
    if world is None or pose is None:
      from openpilot.selfdrive.navigation import sceneworldd
      world, pose = world or sceneworldd.WORLD, pose or sceneworldd.POSE
    self.world_path, self.pose_path = Path(world), Path(pose)
    self.motion = Pose()
    self.reset()

  def reset(self):
    self.runs = []           # (first point, number of points, color)
    self.tunnel = None       # the tunnel ahead of or around the car
    self.located = False     # there is a place on the map to judge that
    self.points = self.pointer = None
    self.pose = self.world = self.stamp = None
    self.next_read = self.next_shape = 0.0
    self.shift = self.shift_at = 0.0
    self.motion.view = None

  def _read(self, now):
    self.next_read = now + .1
    try:
      self.pose = json.loads(self.pose_path.read_bytes())
      stamp = self.world_path.stat().st_mtime_ns
      if stamp != self.stamp:
        with np.load(self.world_path, allow_pickle=False) as data:
          world = {name: data[name] for name in data.files}
        self.world, self.stamp = world, stamp
    except (OSError, ValueError, KeyError, EOFError):
      self.pose = None

  def update(self, now, camera, model, *, night, buildings, period=.05):
    """camera: (near, camera_z, transform of (x, z, height) arrays to the screen). Keeps what is to draw."""
    if now >= self.next_read:
      self._read(now)
    if now < self.next_shape:
      return
    self.next_shape = now + period
    self.tunnel, self.located = None, False
    try:
      view = self.motion.step(self.pose, now)
      runs, points = ([], None) if view is None or self.world is None else self._shape(now, view, camera, model, night, buildings)
    except (ValueError, KeyError, TypeError, IndexError, OverflowError):  # damaged file: the scene goes on without a map
      runs, points = [], None
    # The array has to stay as long as the pointer into it
    self.runs, self.points = runs, points
    self.pointer = None if points is None else rl.ffi.cast('Vector2 *', rl.ffi.from_buffer(points))

  def _shape(self, now, view, camera, model, night, buildings):
    near, camera_z, to_screen = camera
    world, (lat, lon, heading) = self.world, view
    lat0, lon0 = world['origin']
    north, east = (lat - lat0) * DEGREE, (lon - lon0) * DEGREE * math.cos(math.radians(lat))
    if math.hypot(north, east) > 190:
      return [], None
    sine, cosine = math.sin(heading), math.cos(heading)

    def ahead(points):
      n, e = points[..., 0] - north, points[..., 1] - east
      return np.stack((n * cosine + e * sine, e * cosine - n * sine), axis=-1)

    lines = world['lines']
    if len(lines) and model is not None:
      target = road_shift(ahead(lines[:, :4].reshape(-1, 2, 2)), lines[:, 4], outer_lanes(model))
      self.shift += (target - self.shift) * (1 - math.exp(-min(max(now - self.shift_at, 0.), 1.) / 1.2))
      self.shift_at = now
    tunnels = world.get('tunnels', ())
    if len(tunnels) and not self.motion.estimated:  # a guessed place does not tell where a tunnel ends
      self.tunnel = locate(ahead(tunnels[:, :4].reshape(-1, 2, 2)) + (0, self.shift), tunnels[:, 4:],
                           ahead(lines[:, :4].reshape(-1, 2, 2)) + (0, self.shift) if len(lines) else (), model)
    self.located = not self.motion.estimated
    parts, shades = [], []
    for i, layer in enumerate(LAYERS):
      place = world['flat_' + layer]
      if not len(place):
        continue
      place = ahead(place)
      place[..., 1] += self.shift
      z, x = place[..., 0], place[..., 1]
      place = place[(z.max(axis=1) > near) & (z.min(axis=1) < FAR) & (np.abs(x).min(axis=1) < SIDE)]
      distance = np.digitize(place[..., 0].mean(axis=1), BINS)
      order = np.argsort(-distance, kind='stable')
      place = place[order]
      parts.append(np.stack((place[..., 1], place[..., 0], np.zeros(place.shape[:2])), axis=-1))
      shades.append(i * len(HAZE) + distance[order])
    if buildings and len(world['walls']):
      quads, shade = self._walls(ahead, near, camera_z, model)
      parts.append(quads)
      shades.append(shade)
    if not parts:
      return [], None
    quads, index = clip_near(np.concatenate(parts), near)
    if not len(quads):
      return [], None
    # Cut quads were appended, put them back in their place of the drawing order
    order = np.argsort(index, kind='stable')
    shade = np.concatenate(shades)[index[order]]
    points = strip(to_screen(quads[order]))
    edges = [0, *(np.flatnonzero(np.diff(shade)) + 1).tolist(), len(shade)]
    colors = NIGHT_COLORS if night else DAY_COLORS
    return [(6 * a, 6 * (b - a) - 1, colors[shade[a]]) for a, b in zip(edges, edges[1:], strict=False)], points

  def _walls(self, ahead, near, camera_z, model):
    """The visible walls as quads and their shades, those of the farthest building first."""
    walls = self.world['walls']
    place = ahead(walls[:, :4].reshape(-1, 2, 2))
    place[..., 1] += self.shift
    a, b, number = place[:, 0], place[:, 1], walls[:, 5].astype(int)
    nearest = np.full(number.max() + 1, np.inf)
    np.minimum.at(nearest, number, np.hypot(place[..., 0], place[..., 1]).min(axis=1))
    if model is not None and len(model.position.x) > 1:
      # A fix is a few metres off: no house may stand in the way the car is going
      aside = place[..., 1] - np.interp(place[..., 0], model.position.x, model.position.y)
      blocks = (np.abs(aside).min(axis=1) < PATH) | (aside[:, 0] * aside[:, 1] < 0)
      blocks &= (place[..., 0].max(axis=1) > 0) & (place[..., 0].min(axis=1) < model.position.x[-1])
      nearest[number[blocks]] = 0
    nearest = nearest[number]
    # The inside of a building is on the left of each wall, seen from above
    facing = (b[:, 0] - a[:, 0]) * (0 - a[:, 1]) - (b[:, 1] - a[:, 1]) * (camera_z - a[:, 0]) < 0
    use = facing & (nearest > CLEAR) & (place[..., 0].max(axis=1) > near) & (nearest < FAR) & (np.abs(place[..., 1]).min(axis=1) < SIDE)
    order = np.flatnonzero(use)
    order = order[np.lexsort((-(a[order, 0] + b[order, 0]), number[order], -nearest[order]))]
    a, b, height, nearest = a[order], b[order], walls[order, 4], nearest[order]
    quads = np.zeros((len(order), 4, 3))
    quads[:, (0, 3), :2], quads[:, (1, 2), :2] = a[:, None, ::-1], b[:, None, ::-1]
    quads[:, 2:, 2] = height[:, None]
    side = np.abs(b[:, 0] - a[:, 0]) > np.abs(b[:, 1] - a[:, 1])
    return quads, (len(LAYERS) + side) * len(HAZE) + np.digitize(nearest, BINS)

  def draw(self):
    if not self.runs:
      return
    # Corners of curbs and cut quads may be turned either way
    rl.rl_draw_render_batch_active()
    rl.rl_disable_backface_culling()
    for first, count, color in self.runs:
      rl.draw_triangle_strip(self.pointer + first, count, color)
    rl.rl_draw_render_batch_active()
    rl.rl_enable_backface_culling()
