"""Read-only perspective display of current model, lead and navigation messages."""

from functools import partial
from itertools import chain, islice
from math import cos, hypot, isfinite, sin, tanh
import json
from pathlib import Path
import time
from typing import NamedTuple

from openpilot.selfdrive.carrot.server.config import CARROT_WEB_SETTINGS_PATH, WEB_DIR
from opendbc.car.moving_contacts import turn_rate
from openpilot.selfdrive.controls.radar_constants import RADAR_TO_CAMERA
from opendbc.car.hyundai.rear_scan import SURROUND_X
from openpilot.selfdrive.ui.driving_intent import CornerVehicles, RadarVehicles, corner_observations, driving_intent, parking_sectors, turn_near
from openpilot.selfdrive.ui.onroad.lane_change_path import LaneChangePath
from openpilot.selfdrive.ui.onroad import scene_facts, scene_ground
from openpilot.selfdrive.ui.onroad.scene_guard import guarded
from openpilot.selfdrive.ui.onroad.scene_hold import SceneHold
from openpilot.selfdrive.ui.onroad.scene_radar_classes import RadarClasses
from openpilot.selfdrive.ui.onroad.scene_rainbow import RainbowRoad, rainbow_road
from openpilot.selfdrive.ui.onroad.scene_spacing import place
from openpilot.selfdrive.ui.onroad.scene_road_paint import WHITE, YELLOW, LaneChangeMarkings, changing_lanes, current_paint, lane_change_paint, read_paint
from openpilot.selfdrive.ui.onroad.scene_signals import SignalDirection
from openpilot.selfdrive.ui.map_facts import MapFacts, edges
from openpilot.selfdrive.ui.map_signal import BESIDE, HEIGHT, STANDS, MapSignal, told
from openpilot.selfdrive.ui.signal_hold import SignalHold, main_color
from openpilot.selfdrive.ui.onroad.scene_light import SceneLight
from openpilot.selfdrive.ui.onroad import scene_models
from openpilot.selfdrive.ui.onroad.scene_overhead import BrakeStripes, Overhead, brake_demand
from openpilot.selfdrive.ui.onroad.scene_park import ParkedView
from openpilot.selfdrive.ui.onroad.scene_parked import FREE, NEAREST, TAKEN, ParkingLot
from openpilot.selfdrive.ui.onroad.scene_parking import ParkingSpaces
from openpilot.selfdrive.ui.beside_zone import MIDDLE, BesideZones
from openpilot.selfdrive.ui.near_car import NearView
from openpilot.selfdrive.ui.own_car import own_car, own_paint
from openpilot.selfdrive.ui.own_wrap import own_wrap
from openpilot.selfdrive.ui.surroundings import Surroundings
from openpilot.selfdrive.ui.onroad import scene_surroundings
from openpilot.selfdrive.ui.lane_suggestion import LaneSuggester, SlotView, lane, senses_rear, suggestion_text
from openpilot.selfdrive.ui.onroad.scene_squeeze import Squeeze
from openpilot.selfdrive.ui.onroad.scene_steady import SteadyActors
from openpilot.selfdrive.ui.onroad.scene_tunnel import TunnelView, mix
from openpilot.selfdrive.ui.onroad.scene_world import WorldView
from openpilot.selfdrive.ui.scc_lead_monitor import SccLeadMonitor
from openpilot.selfdrive.ui.road_markings import lane_dash_segments
from openpilot.selfdrive.ui.side_handover import SideHandover, gather
from openpilot.selfdrive.ui.vehicle_headings import Headings, radar_targets, told_headings

import numpy as np
import pyray as rl


PATH_COLOR = 0x38CFC6  # of the layout profile, until somebody chooses another one


class RoadStrip(NamedTuple):
  vertices: object
  color: rl.Color


class VehicleStamp(NamedTuple):
  source: rl.Rectangle
  destination: rl.Rectangle
  color: rl.Color


EGO_ART = {"KIA_EV6": 1, "KIA_EV6_PE": 1, "HYUNDAI_IONIQ_5": 2, "HYUNDAI_IONIQ_5_PE": 2, "HYUNDAI_IONIQ_5_N": 2,
           "KIA_SPORTAGE_5TH_GEN": 3, "KIA_CARNIVAL_4TH_GEN": 4}
# Pixel anchors on the straight-ahead (256 × 200) atlas cells. The car
# centerline is at x=118; the baked drop shadow extends farther to the right.
class LampAnchors(NamedTuple):
  rear_y: int
  high_stop_y: int
  mirror_x: int  # left mirror, reflected across the car for the right
  mirror_y: int


EGO_LAMPS = (LampAnchors(126, 88, 45, 33), LampAnchors(97, 53, 50, 24),
             LampAnchors(133, 49, 44, 23), LampAnchors(95, 56, 47, 24), LampAnchors(95, 55, 53, 26))


def fresh(state, service, seconds, now):
  sm = state.sm
  return sm.valid.get(service, False) and sm.recv_frame[service] >= state.started_frame and 0 <= now - sm.logMonoTime[service] / 1e9 < seconds


def road_opening(model):
  """Bracket a possible crossroads using observed widening on both sides of the driving path."""
  if len(model.roadEdges) != 2 or len(model.roadEdgeStds) != 2 or not all(0 <= s < .5 for s in model.roadEdgeStds):
    return None
  grid = np.arange(4., 58., 2.)
  samples = []
  for line in (model.position, model.roadEdges[0], model.roadEdges[1]):
    x, y = np.asarray(line.x), np.asarray(line.y)
    if len(x) != len(y) or len(x) < 5 or not np.isfinite(x).all() or not np.isfinite(y).all() or not (np.diff(x) > 0).all():
      return None
    values = np.interp(grid, x, y, left=np.nan, right=np.nan)
    idx = np.clip(np.searchsorted(x, grid), 1, len(x)-1)
    values[x[idx] - x[idx-1] > 8.] = np.nan
    samples.append(values)
  path, left, right = samples
  margins = np.column_stack((path - left, right - path))
  for i in range(2, len(grid) - 4):
    before = margins[i-2:i]
    if not ((before >= 1.3) & (before <= 10.)).all() or np.max(np.ptp(before, axis=0)) > 1.:
      continue
    base = before.mean(axis=0)
    wide = (margins[i:] - base >= 2.).all(axis=1)
    if not wide[:2].all():
      continue
    ends = np.flatnonzero(~wide)
    if ends.size and 2 <= ends[0] <= 10:
      end = i + ends[0]
      after = margins[end:end+2]
      if len(after) == 2 and (np.abs(after - base) < 1.5).all():
        return float(grid[i]), float(grid[end])
  return None


def vehicle_points(model, radar, corners=(), *, measured_only=False, with_ids=False, standing=frozenset()):
  """Deduplicate unclassified observations in the radar distance frame."""
  found = []
  if radar is not None and not any(
    getattr(radar.radarErrors, key) for key in ("canError", "radarFault", "wrongConfig", "radarUnavailableTemporary")
  ):
    for lead in chain(
      (radar.leadOne, radar.leadTwo), islice(radar.leadsCenter, 24), islice(radar.leadsLeft, 24), islice(radar.leadsRight, 24)
    ):
      track_id = getattr(lead, "radarTrackId", -1)
      if lead.status and (not measured_only or lead.radar) and track_id not in standing:
        found.append((lead.dRel, -lead.yRel, track_id if with_ids and track_id > 0 else -1))
  if model is not None:
    for lead in model.leadsV3:
      if lead.prob > 0.5 and len(lead.x) and len(lead.y):
        found.append((lead.x[0] - RADAR_TO_CAMERA, lead.y[0], -1))
  points = []
  # Side and rear corner returns below one metre are handled by rear_points.
  for z, x, ident in chain(found, ((d, y, -1) for d, y in corners if d >= 1)):
    if not (0 < z <= 110 and abs(x) <= 18):
      continue
    if any((ident >= 0 and ident == other) or
           ((ident < 0 or other < 0) and abs(z-a) < 2 and abs(x-b) < 1.2) for a, b, other in points):
      continue
    points.append((z, x, ident))
  ordered = sorted(points, reverse=True)
  return ordered if with_ids else [(z, x) for z, x, _ in ordered]


def tint(rgb, shade=1.0, alpha=255):
  return rl.Color(*(min(255, int(((rgb >> shift) & 255) * shade)) for shift in (16, 8, 0)), alpha)


def rear_points(car, radar, corners=()):
  points = []
  if car is None or not car.canValid or getattr(car, 'canTimeout', False):
    return ()
  for prefix, sign in (("displayRearLeft", -1), ("displayRearRight", 1)):
    d, y = getattr(car, prefix + "Distance", 0), getattr(car, prefix + "Lateral", 0)
    if 0 < d <= 26 and 0 < y <= 13:
      points.append((-d, sign * y))
  if radar is not None and not any(getattr(radar.radarErrors, k) for k in ("canError", "radarFault", "wrongConfig", "radarUnavailableTemporary")):
    for lead in chain((radar.leadOne, radar.leadTwo), radar.leadsCenter, radar.leadsLeft, radar.leadsRight):
      d, y = lead.dRel, -lead.yRel
      if lead.status and d < 0 and lead.radar and -26 <= d < 0 and abs(y) <= 13 and not any(abs(d-a)<2 and abs(y-b)<1.2 for a,b in points):
        points.append((d, y))
  for d, y in corners:
    if SURROUND_X[0] <= d < 1 and abs(y) <= 13 and not any(abs(d-z) < 2 and abs(y-x) < 1.2 for z, x in points):
      points.append((d, y))
  return tuple(points)


REAR_ROAD = 16.  # m the lane positions beside the car are continued behind it, for the raised view
REAR_FRAMING = 10  # m. A distant follower is drawn when in view, without moving the camera back for it.


def rear_setback(rear):
  return max((max(10, abs(x) * 2) - z for z, x in rear if z >= -REAR_FRAMING), default=0)


class ChaseFraming:
  """Open the view for sustained rear observations, then keep that room for the drive."""
  CONFIRM_SECONDS = .6  # Longer than the longest fresh radar/car packet (.5 s).
  PULLBACK_MPS = 10.

  def __init__(self):
    self.session = self.last = self.pending_since = None
    self.distance = self.target = self.pending = 0.

  def update(self, session, rear, now):
    if self.session != session or self.last is None or now < self.last:
      self.session, self.last, self.pending_since = session, now, None
      self.distance = self.target = self.pending = 0.
    elapsed = now - self.last
    if elapsed > self.CONFIRM_SECONDS:
      self.pending_since = None  # Time spent off-screen cannot confirm an observation.
    self.last = now
    requested = rear_setback(rear)
    if requested <= self.target:
      self.pending_since = None
    elif self.pending_since is None:
      self.pending_since, self.pending = now, requested
    else:
      self.pending = min(self.pending, requested)
      if now - self.pending_since >= self.CONFIRM_SECONDS:
        self.target = self.pending
        self.pending_since = None
    self.distance = min(self.target, self.distance + self.PULLBACK_MPS * min(elapsed, .1))
    return self.distance


class CompactFraming:
  """Raise and move the view back for a close vehicle behind, and return once the road there is clear."""
  RANGE = 9.  # m behind the front bumper. More distant vehicles stay in the small map.
  BACK = 18.  # m, shows this car and the follower completely
  RELEASE_SECONDS = 4.

  def __init__(self, home):
    self.home = self.distance = home
    self.session = self.last = self.since = self.seen = None

  @property
  def tilt(self):
    """0 in the usual view, 1 at the far end."""
    k = min(1., max(0., (self.distance - self.home) / (self.BACK - self.home)))
    return k * k * (3 - 2 * k)

  def update(self, session, rear, now):
    if self.session != session or self.last is None or now < self.last:
      self.session, self.last, self.since, self.seen, self.distance = session, now, None, None, self.home
    elapsed, self.last = min(now - self.last, .1), now
    if any(-self.RANGE <= z < 0 for z, _ in rear):
      self.seen = now
      self.since = now if self.since is None else self.since
      if now - self.since >= ChaseFraming.CONFIRM_SECONDS:
        self.distance = min(self.BACK, self.distance + 11. * elapsed)
    else:
      self.since = None
      if self.seen is not None and now - self.seen >= self.RELEASE_SECONDS:
        self.distance = max(self.home, self.distance - 6. * elapsed)
    return self.distance


EGO_Z = 1.3         # m, where the rear of our own car is drawn
EGO_DRAWN = 4.0     # m, how long it is drawn


def behind_view(z, camera_z):
  """Too close to the camera for even its roof to be in the picture."""
  return z + RADAR_TO_CAMERA - camera_z < 7.


def ego_lamps(car):
  if car is None or not car.canValid or car.canTimeout:
    return False, False, False
  phase = car.turnLampState if getattr(car, "turnLampPhaseValid", False) else "unknown"
  return getattr(car, "brakeLampState", "unknown") == "on", phase in ("left", "both"), phase in ("right", "both")


# Half width, height and full length are icon dimensions, not size measurements.
TRAFFIC_STYLE = {
  'car': (0.88, 1.35, 3.8, 0xA5B2BD),
  'van': (1.0, 1.95, 4.65, 0x9CBFD0),
  'truck': (1.2, 2.6, 5.5, 0x94B9DA),
  'bus': (1.2, 2.65, 6.0, 0x70C8AC),
  'motorcycle': (0.36, 1.28, 1.85, 0xCB99F3),
  'bicycle': (0.29, 1.2, 1.65, 0xAEB3F6),
}


def draw_detected(face, kind, z, x, heading, size, camera_z, *, volume=False, pose=None):
  """heading: measured motion, shown with an arrow. pose: which way to draw the body without one."""
  if kind == 'person':
    color = tint(0xFCB971)
    if not volume:
      face('vehicle', [(x + a * size, z, b * size) for a, b in ((-0.24, 0), (0.24, 0), (0.22, 1.3), (-0.22, 1.3))], color)
      face('vehicle', [(x + a * size, z, b * size) for a, b in ((-0.18, 1.35), (0.18, 1.35), (0.16, 1.72), (-0.16, 1.72))], color)
    if volume:
      for left, right, bottom, top in ((-.20, -.04, 0, .66), (.04, .20, 0, .66),
                                       (-.25, .25, .66, 1.3), (-.15, .15, 1.35, 1.72)):
        for vertices, shade in (
          (((left,-.13,bottom),(right,-.13,bottom),(right,-.13,top),(left,-.13,top)), .84),
          (((right,-.13,bottom),(right,.13,bottom),(right,.13,top),(right,-.13,top)), .68),
          (((left,-.13,top),(right,-.13,top),(right,.13,top),(left,.13,top)), 1.)):
          face('vehicle', [(x+a*size, z+b*size, h*size) for a,b,h in vertices], tint(0xFCB971, shade))
    if heading is not None:
      c, s = cos(heading), sin(heading)
      # A walking direction is distinct from the direction a person is facing.
      face('vehicle', [(x + (a * c + b * s) * size, z + (-a * s + b * c) * size, 0.04) for a, b in ((-0.26, 0.25), (0.26, 0.25), (0, 1.15))], tint(0xFFE4A1))
      face('vehicle', [(x + b * s * size, z + b * c * size, h * size) for b, h in ((0.25, 0.04), (0.25, 0.35), (1.15, 0.04))], tint(0xFFE4A1))
    return

  width, height, length, color = TRAFFIC_STYLE[kind]
  width, height, half = width * size, height * size, length * size / 2
  if heading is None and not volume:
    # A camera-facing class symbol has no world-space heading or motion arrow.
    def symbol(points, paint):
      face('vehicle', [(x + dx, z, up) for dx, up in points], tint(paint))

    if kind in ('motorcycle', 'bicycle'):
      radius = half * .29
      for axle in (-half * .68, half * .68):
        symbol([(axle + radius * a, radius * (1 + b))
                for a, b in ((1, 0), (.7, .7), (0, 1), (-.7, .7), (-1, 0), (-.7, -.7), (0, -1), (.7, -.7))], 0xABBDCA)
      symbol([(-half * .76, radius), (half * .76, radius), (half * .46, height * .65), (-half * .46, height * .65)], color)
    else:
      symbol([(-width, 0), (width, 0), (width, height*.53), (-width, height*.53)], color)
      roof = width * (.60 if kind == 'car' else .91)
      symbol([(-width, height*.53), (width, height*.53), (roof, height), (-roof, height)], 0x637F91)
      if kind == 'bus':
        symbol([(-width*.08, height*.53), (width*.08, height*.53), (width*.08, height), (-width*.08, height)], color)
    return
  if heading is not None:
    pose = heading
  elif pose is None:
    pose = .55 if kind in ('motorcycle', 'bicycle') else 0.
  c, s = cos(pose), sin(pose)

  def oriented(points, paint):
    face('vehicle', [(x + a * c + b * s, z - a * s + b * c, h) for a, b, h in points], paint)

  # Both ends are symmetric. Neither image displacement nor radar establishes
  # which end is the front of a reversing vehicle.
  def shell(bottom, roof, base_width, base_half, top_width, top_half, paint):
    signs = ((-1, -1), (1, -1), (1, 1), (-1, 1))
    base = [(a * base_width, b * base_half, bottom) for a, b in signs]
    top = [(a * top_width, b * top_half, roof) for a, b in signs]

    def depth(i):
      a, b, _ = base[i]
      u, v, _ = base[(i + 1) % 4]
      return -(a + u) * s + (b + v) * c

    for i in sorted(range(4), key=depth, reverse=True):
      j = (i + 1) % 4
      oriented([base[i], base[j], top[j], top[i]], tint(paint, 0.74 if i % 2 else 0.84))
    oriented(top, tint(paint))

  if kind == 'car':
    shell(0.12 * size, height * 0.56, width, half, width, half, color)
    shell(height * 0.56, height, width * 0.87, half * 0.72, width * 0.68, half * 0.45, 0x526374)
    oriented([(a*width, b*half, height+.005) for a,b in ((-.65,-.44),(.65,-.44),(.65,.44),(-.65,.44))], tint(0xCED6DD))
    for sign in (-1, 1):
      oriented([(a*width, -half, h*height) for a,h in ((sign*.52,.39),(sign*.94,.39),(sign*.94,.48),(sign*.52,.48))], tint(0x893B41))
  elif kind == 'van':
    shell(0.12 * size, height * 0.55, width, half, width, half, color)
    shell(height * 0.55, height, width, half, width * 0.88, half * 0.80, 0x819BA9)
  elif kind in ('bicycle', 'motorcycle'):
    for end in (-1, 1):
      center = end * half * 0.68
      rim = [
        (0, center + dy * half * 0.31, (0.35 + dz * 0.31) * size)
        for dy, dz in ((1, 0), (0.7, 0.7), (0, 1), (-0.7, 0.7), (-1, 0), (-0.7, -0.7), (0, -1), (0.7, -0.7))
      ]
      oriented(rim, tint(0x344651))
      hub = [(a, center + (b - center) * .42, .35 * size + (h - .35 * size) * .42) for a, b, h in rim]
      oriented(hub, tint(0xC2CDD5))
    height *= .84
    shell(0.43 * size, height, width, half * 0.57, width * 0.58, half * 0.32, color)
  else:
    shell(0.13 * size, height, width, half, width * 0.96, half * 0.98, color)
    if kind == 'bus':
      side = 1 if (z - camera_z) * s - x * c > 0 else -1
      for start in (-0.85, -0.4, 0.05, 0.5):
        oriented([(side * width, b * half, h * height) for b, h in ((start, 0.58), (start + 0.32, 0.58), (start + 0.32, 0.86), (start, 0.86))], tint(0x465F6E))
  # This arrow is ground motion and changes sides when the measured travel reverses.
  if heading is None:
    return
  arrow = tint(0xFFF2BB)
  oriented([(-width * 0.65, -half * 0.25, height + 0.03), (width * 0.65, -half * 0.25, height + 0.03), (0, half * 0.42, height + 0.03)], arrow)
  # The vertical fin keeps a transverse arrow legible on the low, 240px chase view.
  oriented([(0,-half*.25,height+.03),(0,-half*.25,height+.32*size),(0,half*.42,height+.03)], arrow)


def draw_signal_head(face, z, x, height, horizontal, color, fraction, camera_z):
  # Enlarge distant housings for the small display while leaving their 3-D
  # centre anchored to the measurement. Lamp positions follow the camera crop.
  unit = max(.44, (z-camera_z) * .020)
  half_w, half_h = (1.65, .62) if horizontal else (.62, 1.65)

  def surface(points, paint):
    face('vehicle', [(x+a*unit, z+b*unit, height+h*unit) for a,b,h in points], tint(paint))

  side = -half_w if x >= 0 else half_w
  cap = -half_h if height >= 4. else half_h
  surface([(side,0,-half_h),(side,.7,-half_h),(side,.7,half_h),(side,0,half_h)], 0x465561)
  surface([(-half_w,0,cap),(half_w,0,cap),(half_w,.7,cap),(-half_w,.7,cap)], 0x788893)
  for inset, paint in ((0., 0x83949B), (.09, 0x253038)):
    w, h = half_w-inset, half_h-inset
    outline = [(-w,-h+.15),(-w+.15,-h),(w-.15,-h),(w,-h+.15),(w,h-.15),(w-.15,h),(-w+.15,h),(-w,h-.15)]
    surface([(a, -inset, b) for a,b in outline], paint)
  lit = min(2, int(fraction*3)) if color != 'unknown' else -1
  for i in range(3):
    cx, cy = (i-1, 0.) if horizontal else (0., 1-i)
    bulb = [(cx+.40*a, -.11, cy+.40*b) for a,b in SIGNAL_DISC]
    surface(bulb, SIGNAL_COLORS[color] if i == lit else 0x43535D)


SIGNAL_DISC = tuple((cos(i*np.pi/4), sin(i*np.pi/4)) for i in range(8))
SIGNAL_COLORS = {'red': 0xFF514C, 'yellow': 0xFFD64D, 'green': 0x51E7A2}


def draw_signal_direction(faces, rect, style, marker, horizon=118):
  # Project the same housing at fixed scale when distance is unknown.
  if marker.reference == 'bearing':
    u = .435 + .74*marker.x + style['vehicle_x']/100
    elevation = 740*marker.y/450
    # Overhead heads often sit above the chase view's horizon. Compress that
    # angular span smoothly instead of stacking them on the top screen edge.
    # Keep the entire viewfinder below the status row as a light passes overhead.
    # This is display-only compression; calibrated world positions are unchanged.
    span = .14
    v = horizon/450 - (span*tanh(elevation/span) if elevation > 0 else elevation) + style['vehicle_y']/100
  else:
    u, v = marker.x, marker.y
  unit = max(3., rect.height*.021)
  w, h = (1.8, .8) if marker.horizontal else (.8, 1.8)
  cx = rect.x + min(max(u*rect.width, (w+1)*unit), rect.width-(w+1)*unit)
  cy = rect.y + min(max(v*rect.height, (h+1)*unit), rect.height-(h+1)*unit)

  def orthographic(_layer, points, color):
    vertices = rl.ffi.new("Vector2[]", [(cx+(x-.22*z)*unit, cy-(y+.12*z)*unit) for x, z, y in points])
    faces.append((vertices, color))

  # Local model coordinates only. No world range is assigned to this head.
  draw_signal_head(orthographic, 0., 0., 0., marker.horizontal, marker.color, marker.fraction, -50.)


class RealityScene:
  # Keep the ego artwork near the bottom of the 476 x 240 view at a constant scale.
  COMPACT_SETBACK = 1.5

  def __init__(self, style, *, font=None, translate=str, compact_chase=False):
    self.style = style
    self.compact_chase = compact_chase
    self.paint_packet = (0, ())
    self.paint = ()
    self.lane_markings = LaneChangeMarkings()
    self.lane_change_path = LaneChangePath()
    self.lane_session = None
    self.zoom = 1.
    self.radar_classes = RadarClasses()
    self.scene_exposure = None
    self.font = font
    self.translate = translate
    self.map_input = self.texture = None
    self.inset_map = True
    self.next_demand = self.image_time = 0
    self.key = None
    self.faces = []
    self.vehicle_texture = None
    self.ego_art = 0
    self.last_geometry = 0.
    self.geometry_guard = None
    self.objects = self.junction = self.unplaced = self.cells = ()
    self.surface_points = self.surface_bands = ()
    self.surface_expiry = 0.
    self.signals = self.signal_rows = ()
    self.signal_hint = self.new_hint = None
    self.signal_hold, self.map_signal, self.facts = SignalHold(), MapSignal(), MapFacts()
    self.surroundings, self.around, self.show_around = Surroundings(), None, False
    self.around_due = 0.
    self.signal_distance, self.signals_key = None, ()  # to the light on the map, what a new picture of the lights needs
    self.signal_seen = None  # what the camera recognizes right now
    self.hint_until = 0.
    self.next_objects = 0.
    self.corners = ()
    self.corner_sides = (False, False)
    self.parking_sectors = ()
    self.corner_frame = None
    self.corner_vehicles = CornerVehicles()
    self.radar_vehicles = RadarVehicles()
    self.standing = frozenset()  # front radar targets beside the path that are no vehicles
    self.handover = SideHandover()
    self.hold = SceneHold()
    self.lenses = ()
    self.rainbow = self.steering = False
    self.plain = False       # the driving model's own view
    self.real = None         # RealRoad while the camera's picture is wanted on the road
    self.real_shown = False
    self.seen_vehicles = ()  # (ahead of the camera, right, half width, height, length)
    self.sides, self.accents = scene_ground.Sides(), ()
    self.above, self.over = Overhead(), Overhead()  # as it moves, and as the geometry was made
    self.stripes, self.cause = BrakeStripes(), None
    self.zones = BesideZones()
    self.slot, self.squeeze, self.squeezed = SlotView(), Squeeze(), None  # free place beside us, room to very close vehicles
    self.close, self.close_faces = NearView(), []  # parking sensors and vehicles right beside us
    self.solid = None        # SolidModels, None draws the simple shapes and the sprite
    self.solid_tried = False
    self.solids, self.own, self.solid_signals = (), None, ()
    self.steady = SteadyActors()
    self.parking, self.spaces = ParkingSpaces(), {}
    self.lot, self.lot_motion = ParkingLot(), None  # which vehicle stands in which space
    self.low = 0.            # 1: the raised view has come down below the ceiling of a tunnel
    self.last_draw = None
    self.speed = 0.
    self.free = []           # (right, forward, nearest) of the free spaces, each has a P on the ground
    self.stop_signs, self.signs, self.sign_packet = scene_ground.StopSigns(), (), (None, ())
    self.named = ()  # the camera's objects as they are shown
    self.headings = Headings()
    self.framing = CompactFraming(self.COMPACT_SETBACK if compact_chase else 0.)
    self.backdrop = None  # the whole area under the instruments, if the road is only a part of it
    self.tilt = 0.
    self.lift = 4.  # m the view rises for a follower
    self.far_rear = ()
    self.park = ParkedView()
    self.light = SceneLight()
    self.tunnel = TunnelView()
    self.next_tunnel = 0.
    self.wide_framing = ChaseFraming()
    self.rendered_setback = 0.
    self.opening = None
    self.next_style_check = 0
    self.settings_stamp = None
    self.world = WorldView()
    self.show_world = True
    self.ego_scale = self.chosen_scale = (1, 1, 1)
    self.chosen_car, self.own_car, self.chosen_paint = 'auto', None, None
    self.chosen_wrap = None
    try:
      self.vehicle_scales = json.loads((Path(WEB_DIR) / "src/features/cockpit/vehicle_scales.json").read_bytes())
    except (OSError, ValueError):
      self.vehicle_scales = {}

  def update_appearance(self, now):
    if now < self.next_style_check:
      return
    self.next_style_check = now + 2
    path = Path(CARROT_WEB_SETTINGS_PATH)
    try:
      stamp = path.stat().st_mtime_ns
      if stamp != self.settings_stamp:
        settings = json.loads(path.read_bytes())
        self.chosen_car = settings.get("vision_vehicle_model") or 'auto'
        self.chosen_paint = own_paint(settings.get("vision_vehicle_color"))
        self.chosen_wrap = own_wrap(settings.get("vision_vehicle_wrap"))
        self.chosen_scale = self.vehicle_scales.get(self.chosen_car, (1, 1, 1))
        self.show_world = settings.get("vision_osm_world") is not False
        self.settings_stamp = stamp
    except (OSError, ValueError, AttributeError, TypeError):
      self.chosen_car, self.chosen_scale = 'auto', (1, 1, 1)
      self.settings_stamp = None

  @property
  def raised(self):
    """The higher view with solid vehicles. The camera's own picture on the road keeps the lower one."""
    return self.solid is not None and self.real is None and not self.plain

  @property
  def horizon(self):
    if self.raised:
      return 62 - 30 * self.tilt + 44 * self.low
    return 118 - 84 * self.tilt

  @property
  def night(self):
    """Light instruments, also over the camera's picture."""
    return self.real_shown or self.light.night

  def load_models(self):
    self.solid_tried = True
    try:
      self.solid = scene_models.SolidModels()
    except Exception:  # an old graphics driver: the simple shapes stay
      from openpilot.common.swaglog import cloudlog
      cloudlog.exception('3D models')

  def update_signals(self, sm, state, now, car_ok):
    """A recognized traffic light stays while single pictures miss it."""
    rows, hint = self.signal_rows, self.new_hint if now < self.hint_until else None
    if rows and not (car_ok and sm["carState"].standstill and abs(sm["carState"].vEgo) < .1):
      driving = car_ok and sm["carState"].gearShifter == 'drive'
      rows = tuple(row for row in rows if not isinstance(row, SignalDirection) or
                   row.reference == 'hud' or (driving and row.reference == 'bearing'))
    planner, speed, turn = 0, 0., 0.
    if fresh(state, "longitudinalPlan", .5, now) and not getattr(sm["longitudinalPlan"], 'signalDetectionSuspended', False):
      planner = int(getattr(sm["longitudinalPlan"], 'trafficState', 0))
    if car_ok:
      speed, turn = sm["carState"].vEgo, turn_rate(sm["carState"].vEgo, sm["carState"].steeringAngleDeg)
    self.signal_seen = main_color(rows) or ('unknown' if hint else None)
    rows, hint, lamp = self.signal_hold.update(now, rows, hint, planner, speed, turn)
    path = None
    if fresh(state, "modelV2", .5, now) and len(sm["modelV2"].position.x) > 1:
      way = sm["modelV2"].position
      def path(d):
        return float(np.interp(d, way.x, way.y))
    self.signals, self.signal_hint, shown, self.signal_distance = self.map_signal.update(now, speed if car_ok else 0., rows, hint, lamp, planner, path)
    self.facts.update(now, speed if car_ok else 0., self.signal_distance, edges(sm['modelV2']) if fresh(state, 'modelV2', .5, now) else (None, None))
    if lamp and shown is None:
      self.signal_seen = None  # nothing but tail lamps and signs on a motorway
    # One that the map keeps in its place comes nearer with every picture. That alone draws nothing anew
    self.signals_key = tuple(row[2:] if self.signal_distance is not None and not isinstance(row[0], str) and row[2] == HEIGHT else row for row in self.signals)

  @guarded
  def draw(self, rect, state, model_only=False):
    now = time.monotonic()
    self.real_shown = self.real is not None and not model_only and self.real.ready(now)
    self.plain = model_only
    if not self.solid_tried and not model_only and rl.is_window_ready():
      self.load_models()
    dt, self.last_draw = 0. if self.last_draw is None else max(0., min(.1, now - self.last_draw)), now
    below = 1. if self.light.inside and not self.light.leaving else 0.
    self.low += max(-dt / 1.2, min(dt / 1.2, below - self.low))
    model_ok = fresh(state, "modelV2", 0.5, now)
    radar_ok = not model_only and fresh(state, "radarState", 0.5, now)
    sm = state.sm
    car_ok = not model_only and fresh(state, "carState", 0.5, now) and sm["carState"].canValid and not sm["carState"].canTimeout
    tracks = sm["liveTracks"] if car_ok and fresh(state, "liveTracks", .35, now) else None
    scan = tracks.cornerScanMonoTime if tracks is not None else 0
    frame = (sm.recv_frame["liveTracks"], not scan or 0 <= now - scan / 1e9 < .5) if tracks is not None else None
    if frame != self.corner_frame:
      # Every return counts for the distance rings, only vehicles are drawn.
      returns, self.corner_sides = corner_observations(tracks, now)
      self.parking_sectors = parking_sectors(returns, self.corner_sides)
      self.corners = self.corner_vehicles.positions(tracks, sm["carState"] if car_ok else None, now)
      if tracks is not None:
        path = sm["modelV2"].position if model_ok else None
        self.headings.update(radar_targets(tracks), sm["carState"].vEgo, sm["carState"].steeringAngleDeg, now,
                             (path.x, path.y) if path is not None else None, told_headings(tracks))
      else:
        self.headings.reset()
      self.corner_frame = frame
    if model_only or not self.raised or self.lane_session != state.started_frame:
      self.park.reset()
    else:
      self.park.update(sm["carState"] if car_ok else None, dt)
    if model_only or not self.raised or self.lane_session != state.started_frame:
      self.above.reset()
    else:
      self.above.update(sm["carState"] if car_ok else None, dt)
    if not model_only:
      control = sm["carControl"] if fresh(state, "carControl", .5, now) else None
      self.stripes.update(brake_demand(sm["carState"] if car_ok else None, control), dt)
      lead = sm["radarState"].leadOne if radar_ok and self.stripes.on else None
      self.cause = (lead.dRel, -lead.yRel) if lead is not None and lead.status else None
      self.slot.update(lane_suggestion(state, now) if self.raised else None, dt)
      seen = [(row.shown_d, row.shown_y) for row in self.steady.shown if row.opacity > .3]
      car = sm["carState"] if car_ok and self.raised else None
      self.zones.update(car is not None and car.leftBlindspot, car is not None and car.rightBlindspot, seen, dt)
    alone = self.park.fade == 1.  # nothing but our own car
    lamps = ego_lamps(sm["carState"] if car_ok else None)
    rear = rear_points(sm["carState"] if car_ok else None, sm["radarState"] if radar_ok else None, self.corners)
    if not model_only:
      self.standing = self.radar_vehicles.standing(sm["radarState"] if radar_ok else None, sm["carState"] if car_ok else None, now, tracks)
    close_view = self.compact_chase and not model_only
    if self.lane_session != state.started_frame:
      if self.lane_session is not None:
        self.next_objects = 0.
      self.lane_markings = LaneChangeMarkings()
      self.lane_change_path = LaneChangePath()
      self.lane_session = state.started_frame
      self.radar_classes = RadarClasses()
      self.scene_exposure = None
    # The view has to show the vehicles where they are drawn.
    drawn_rear = rear if model_only else tuple((self.placed(z, 'car') - RADAR_TO_CAMERA, x) for z, x in rear)
    setback = (self.wide_framing if model_only else self.framing).update(
      (state.started_frame, model_only), (*drawn_rear, (-4.9, 0.)) if self.close.backing and self.raised else drawn_rear, now)
    if not model_only:
      self.show_around = bool(getattr(state, 'show_surroundings', False)) and self.raised and not self.real_shown
      if self.around is None or now >= self.around_due or now < self.around_due - 1.:
        self.around_due = now + .1
        self.around = self.surroundings.update(sm, now, self.facts.lanes)
    shown_around = self.around if self.show_around else None
    lane_codes = ()
    if close_view and model_ok and car_ok:
      car = sm["carState"]
      lane_time = car.laneLineInfoMonoTime * 1e-9
      if lane_time > 0 and 0 <= now - lane_time < .35 and abs(sm.logMonoTime["modelV2"] * 1e-9 - lane_time) < .2:
        lane_codes = (None, car.leftLaneLine, car.rightLaneLine, None)
        if self.around is not None and all(self.around['marks']):  # without the short mistakes of the camera
          lane_codes = (None, *self.around['marks'], None)
    if now >= self.next_objects or 0 < self.surface_expiry <= now:
      from openpilot.selfdrive.ui.onroad.scene_objects import read_scene, read_stop_signs, signal_hint
      from openpilot.selfdrive.ui.onroad.scene_occupancy import read_surface
      surface = read_surface(now)
      self.objects, self.junction, self.unplaced, self.signals, self.scene_exposure, self.lenses = read_scene(
        now, include_signals=True, with_stamp=True, with_lenses=True, surface=surface)
      self.signal_rows, (self.new_hint, ttl) = self.signals, signal_hint(sm, now, state.started_frame)
      self.sign_packet = read_stop_signs(now)
      self.hint_until = now + ttl/1000
      surface = surface.display(now)
      self.cells, self.surface_expiry = surface.cells, surface.expires
      self.surface_points, self.surface_bands = surface.points, surface.bands
      if getattr(state, 'device_scene_eco', False):
        self.surface_points = self.surface_bands = ()
        if close_view:
          self.cells = ()
      self.paint_packet = read_paint() if close_view and model_ok else (0, ())
      self.next_objects = now + .1
    self.update_signals(sm, state, now, car_ok)
    self.paint = current_paint(self.paint_packet, sm["modelV2"].timestampEof) if close_view and model_ok else ()
    self.update_appearance(now)
    if not model_only and self.vehicle_texture is None:
      from openpilot.system.ui.lib.application import gui_app
      self.vehicle_texture = gui_app.texture("vehicle_models/road_vehicles.png")
    fingerprint = getattr(getattr(state, "CP", None), "carFingerprint", "")
    self.ego_art = EGO_ART.get(fingerprint, 0)
    self.own_car = own_car(fingerprint, self.chosen_car) if self.raised else None
    if self.solid is not None:
      self.solid.wrap = self.chosen_wrap
    self.ego_scale = (self.solid.fit(self.own_car) if self.own_car else None) or self.chosen_scale
    objects, linked = self.objects, ()
    class_keys = ()
    if close_view:
      objects, linked = self.radar_classes.resolve(sm, objects, self.scene_exposure, now, valid=car_ok)
      class_keys = tuple((row[0], row[4]) for row in linked)
    if car_ok and not model_only:
      car = sm["carState"]
      seen = [(d + RADAR_TO_CAMERA, y) for d, y in (*vehicle_points(None, sm["radarState"] if radar_ok else None, self.corners, measured_only=True,
                                                                    standing=self.standing), *rear)] + [(row[1], row[2]) for row in linked]
      objects = self.hold.update(objects, self.scene_exposure, self.lenses, car.vEgo, turn_rate(car.vEgo, car.steeringAngleDeg), now, seen)
    elif not model_only:
      self.hold.reset()
    self.named = (*objects, *(row[:4] for row in linked))
    objects = tuple(objects) + tuple((*row[:5], row[6]) for row in linked)
    measured = ()
    if car_ok:
      car = sm["carState"]
      measured = gather(objects, sm["radarState"] if radar_ok else None, self.standing, self.corners, car)
      beside = self.handover.update(
        measured, car.vEgo, (car.leftBlindspot, car.rightBlindspot), now, front_corners=self.handover.front_corners(tracks, now))
      objects = (*objects, *((kind, d + RADAR_TO_CAMERA, y, None) for kind, d, y, *_ in beside))
    else:
      beside = ()
    if model_only or not self.raised:
      self.close.reset()
    else:
      car = sm["carState"] if car_ok else None
      self.close.update(now, car, self.close.read(getattr(state, 'CP', None), car, now), measured, dt)
    self.signs = () if model_only or not car_ok else self.stop_signs.update(
      *self.sign_packet, sm["carState"].vEgo, turn_rate(sm["carState"].vEgo, sm["carState"].steeringAngleDeg), now)
    self.spaces, self.lot_motion = {}, None
    self.speed = 0.
    if car_ok and not model_only:
      car = sm["carState"]
      self.speed = car.vEgo
      speed = -car.vEgo if getattr(car, 'gearShifter', None) == 'reverse' else car.vEgo
      self.lot_motion = speed, turn_rate(speed, car.steeringAngleDeg)
      self.spaces = self.parking.update(now, *self.lot_motion)
    # Drop path accents on eco, invalid telemetry or recovery.
    detailed = bool(model_ok and car_ok and not model_only and not getattr(state, 'device_scene_eco', False)
                    and getattr(state, 'egpu_label', None) and getattr(getattr(state, 'model_transition', None), 'current', None) == 'usbGpu')
    # Drop expired sources and reflect lamp/view/viewport transitions immediately.
    lift = 1.2 if self.light.inside else 4.  # below the ceiling of a tunnel
    # The same switch and condition as on the camera view.
    self.rainbow = bool(not model_only and car_ok and getattr(state, 'rainbow_path', False) and getattr(state, 'lat_active', False))
    self.steering = bool(car_ok and getattr(state, 'lat_active', False))
    guard = (self.real_shown, self.rainbow, self.steering, round(self.light.value, 1), len(self.signs), lift,
             round(self.low, 2), round(self.above.way, 2), round(self.slot.level, 1), round(self.zones.level[-1], 1), round(self.zones.level[1], 1), self.close.key, self.raised, tuple(self.spaces), model_only,
             model_ok, radar_ok, car_ok, lamps, self.objects, class_keys, self.junction, self.cells,
             self.surface_points, self.surface_bands, self.signals_key, self.signal_hint, self.ego_art, self.own_car, self.chosen_paint, self.chosen_wrap,
             self.ego_scale, self.zoom, rect.x, rect.y, rect.width, rect.height, state.started_frame, len(rear), bool(self.corners),
             len(beside), len(self.standing), lane_codes, self.paint, detailed,
             shown_around and (tuple(shown_around['still']), shown_around['hold'] and (shown_around['hold']['side'], shown_around['hold']['why'])))
    key = (sm.recv_frame["modelV2"] if model_ok else -1, sm.recv_frame["radarState"] if radar_ok else -1, rear, frame, setback)
    period = 1 / (12 if getattr(state, "device_scene_eco", False) else 20)
    if guard != self.geometry_guard or ((key != self.key or self.steady.busy or self.spaces or self.lot.added) and now - self.last_geometry >= period):
      self.tilt, self.lift, self.over.way = 0. if model_only else self.framing.tilt, lift, self.above.way
      self.faces = self.geometry(rect, sm["modelV2"] if model_ok else None, sm["radarState"] if radar_ok else None,
                                 car_ok, lamps, rear, objects, model_only, setback=setback, lane_codes=lane_codes, detailed=detailed, now=now)
      self.rendered_setback = setback
      self.key = key
      self.geometry_guard, self.last_geometry = guard, now
    eco = getattr(state, "device_scene_eco", False)
    self.light.update(state.started_frame, now, getattr(state, "light_sensor", -1), sm["carState"].vEgo if car_ok else 0.,
                      self.world.tunnel if not model_only else None, self.world.located,
                      getattr(state, 'device_scene_light', 0))
    if not model_only:
      self.light.share(now)
    night = self.light.night
    if self.show_world and not model_only and not self.real_shown and not alone:
      self.world.update(now, self.world_camera(rect, self.rendered_setback), sm["modelV2"] if model_ok else None,
                        night=night, buildings=not eco, period=period)
    else:
      self.world.hide()
      if not model_only:  # a tunnel is also known while the map is not drawn
        self.world.find(now, sm["modelV2"] if model_ok else None, period)
    area = self.backdrop or rect
    if self.real_shown:
      self.real.draw(area, rect, self.style, self.chase_camera(rect, self.rendered_setback), self.horizon)
      # The speed and the signs have to stay readable
      rl.draw_rectangle_gradient_h(int(area.x), int(area.y), int(area.width * .3), int(area.height), rl.Color(6, 8, 10, 165), rl.Color(6, 8, 10, 0))
      rl.draw_rectangle_gradient_v(int(area.x), int(area.y), int(area.width), int(area.height * .24), rl.Color(6, 8, 10, 80), rl.Color(6, 8, 10, 0))
    else:
      low = self.draw_background(area)
      if not alone:
        self.draw_world(rect, area, low, sm["modelV2"] if model_ok else None, model_only, now, period)
    faces, marks = ((), ()) if alone else (self.faces, self.accents)
    accents = iter((*marks, (len(faces), None)))
    place_at, accent = next(accents)
    for index, item in enumerate(chain(faces, (None,))):
      while accent is not None and place_at <= index:
        accent.draw(self.font or rl.get_font_default())
        place_at, accent = next(accents)
      if item is None:
        break
      if isinstance(item, RainbowRoad):
        item.draw(now)
      elif isinstance(item, VehicleStamp):
        rl.draw_texture_pro(self.vehicle_texture, item.source, item.destination, rl.Vector2(0, 0), 0, item.color)
      else:
        vertices, color = item
        draw = rl.draw_triangle_strip if isinstance(item, RoadStrip) else rl.draw_triangle_fan
        draw(rl.ffi.addressof(vertices, 0), len(vertices), color)
    if self.free and not model_only and not self.real_shown and not alone:
      self.draw_free(rect)
    if self.raised and not model_only and not self.real_shown and not alone and not self.park.way and (self.facts.bridge or self.facts.zebras):
      scene_facts.draw_ground(self.world_camera(rect, self.rendered_setback), self.facts, sm["modelV2"] if model_ok else None, self.light.value)
    if self.raised and (self.solids or self.own or self.solid_signals):
      camera_z, camera_height = self.chase_camera(rect, self.rendered_setback)
      to_screen = scene_models.screen(rect, camera_z, camera_height, self.horizon_of(rect),
                                      self.style['vehicle_x'] / 100, self.style['vehicle_y'] / 100, self.over.heights)
      if self.park.way:
        if not alone:
          self.solid.draw(to_screen, self.solids, None, self.solid_signals, self.light.value, camera_z)
        self.draw_parked(rect, area, camera_z, camera_height)
      else:
        self.solid.draw(to_screen, self.solids, self.own, self.solid_signals, self.light.value, camera_z)
        for vertices, color in self.close_faces:
          rl.draw_triangle_fan(rl.ffi.addressof(vertices, 0), len(vertices), color)
        if not model_only and not self.real_shown and self.over.part < .5:
          self.draw_ahead(rect, to_screen, getattr(state, 'is_metric', True))
    if getattr(state, "device_scene_dim", False):
      rl.draw_rectangle_rec(area, tint(0x0B1815, alpha=66))
    if not close_view and (model_only or (self.named and not self.raised) or self.unplaced):
      face_font = self.font or rl.get_font_default()

      def label(text, x, y, size, color):
        rl.draw_text_ex(face_font, text, rl.Vector2(x, y), size, 0, color)

      if self.named and not self.raised:
        from openpilot.system.ui.lib.text_measure import measure_text_cached
        font = max(10, int(rect.height * .025))
        occupied = []
        camera_z, camera_height = self.chase_camera(rect, self.rendered_setback)
        for kind, z, x, *_ in sorted(self.named, key=lambda obj: obj[1]):
          if car_ok and (kind in TRAFFIC_STYLE or kind == 'person'):
            z = self.placed(z - RADAR_TO_CAMERA, kind)
          scale = 740 / (z - camera_z)
          px = rect.x + rect.width * ((435 + x * scale) / 1000 + self.style["vehicle_x"] / 100)
          py = rect.y + rect.height * ((self.horizon + (camera_height - 1.8) * scale) / 450 + self.style["vehicle_y"] / 100) - font * 1.4
          name = self.translate(kind)
          width = int(measure_text_cached(face_font, name, font).x)
          if (rect.x <= px - width/2 and px + width/2 <= rect.x + rect.width and rect.y <= py < rect.y + rect.height - font
              and all(abs(px - ox) > (width + ow)/2 + 2 or abs(py - oy) > font + 2 for ox, oy, ow in occupied)):
            rl.draw_rectangle(int(px - width/2 - 2), int(py - 1), width + 4, font + 2, tint(0x18232F, alpha=210))
            label(name, px - width/2, py, font, rl.WHITE)
            occupied.append((px, py, width))
        if model_only:
          label(self.translate("Road camera detector"), int(rect.x + rect.width * .03), int(rect.y + rect.height * .79),
                     max(10, int(rect.height * .03)), rl.SKYBLUE)
      if self.unplaced:
        classes = ", ".join(f"{self.translate(kind)} ×{count}" for kind, count in self.unplaced)
        label(self.translate("Image only") + " · " + classes, int(rect.x + rect.width * .03), int(rect.y + rect.height * .84),
              max(10, int(rect.height * .027)), rl.SKYBLUE)
      if model_only and self.junction:
        label(self.translate("Junction map") + " · © OpenStreetMap", int(rect.x + rect.width * .03),
              int(rect.y + rect.height * .18), max(11, int(rect.height * .03)), rl.SKYBLUE)
      if self.opening:
        label(self.translate("Possible junction") + f"  {self.opening[0]:.0f} m", int(rect.x + rect.width * .03),
                     int(rect.y + rect.height * .12), max(11, int(rect.height * .033)), rl.SKYBLUE)
      if model_only and not model_ok:
        label(self.translate("Driving model unavailable"), int(rect.x + rect.width * .32), int(rect.y + rect.height * .46),
                     max(13, int(rect.height * .045)), rl.LIGHTGRAY)
    if model_only:
      self.far_rear = ()
      return
    if self.inset_map:
      self.draw_map(rect, state, now)
    # Vehicles too far behind for the chase view go to the small map of the instruments.
    camera_z = self.chase_camera(rect, self.rendered_setback)[0]
    self.far_rear = tuple(point for point, (z, _) in zip(rear, drawn_rear, strict=True) if behind_view(z, camera_z))
    if car_ok:
      car = sm["carState"]
      # Range-clipped returns establish a side only. Neutral radar arcs in the
      # screen margin remain distinct from the amber blind-spot warning below.
      low_speed = abs(getattr(car, 'vEgo', float('inf'))) <= 15 / 3.6
      for name, x, y, angle in (('left', .055, .285, 180), ('right', .945, .285, 0), ('ahead', .50, .26, 270), ('rear', .50, .94, 90)):
        if ((low_speed and name in self.parking_sectors) or (name == 'left' and self.corner_sides[0])
            or (name == 'right' and self.corner_sides[1])):
          center = rl.Vector2(rect.x + rect.width * x, rect.y + rect.height * y)
          for radius in (rect.height * .018, rect.height * .035):
            rl.draw_ring(center, radius, radius + max(1., rect.height * .006), angle - 50, angle + 50, 10, tint(0x9CB6C4))

  def draw_background(self, area):
    low = tint(mix(*scene_ground.SKY[1], self.light.value))
    rl.draw_rectangle_gradient_v(int(area.x), int(area.y), int(area.width), int(area.height),
                                 tint(mix(*scene_ground.SKY[0], self.light.value)), low)
    return low

  def draw_parked(self, rect, area, camera_z, camera_height):
    """The road fades below our own car, which stays the same model the whole way."""
    top, low = (mix(*pair, self.light.value) for pair in scene_ground.SKY)
    alpha = round(255 * self.park.fade)
    rl.draw_rectangle_gradient_v(int(area.x), int(area.y), int(area.width), int(area.height), tint(top, alpha=alpha), tint(low, alpha=alpha))
    if self.own is not None:
      middle = self.own[0] + scene_models.OWN_LENGTH / 2 * self.own[2][2]
      to_screen = self.park.screen(rect, camera_z, camera_height, self.horizon_of(rect), self.style['vehicle_x'] / 100, self.style['vehicle_y'] / 100, middle)
      self.solid.draw(to_screen, (), self.own, (), self.light.value, camera_z, front=True)

  def draw_world(self, rect, area, low, model, model_only, now, period):
    if not (self.light.inside and not self.light.leaving):
      self.world.draw()
    span = None if model_only else self.light.tunnel
    if span is None:
      self.tunnel.shape(None, None, 0., 0., False)
    elif now >= self.next_tunnel or not self.tunnel.runs:
      self.next_tunnel = now + period
      path = (model.position.x, model.position.y) if model is not None else None
      self.tunnel.shape(self.world_camera(rect, self.rendered_setback), span, self.light.travel, self.light.value, self.light.outside, path)
    self.tunnel.draw(area, low)

  @property
  def own_length(self):
    return scene_models.OWN_LENGTH if self.raised else EGO_DRAWN

  def placed(self, d, kind, heading=None):
    size = self.style['vehicle_size'] / 100
    half = 0. if kind == 'person' else (scene_models.LENGTH[kind] if self.raised else TRAFFIC_STYLE[kind][2]) * size / 2
    if self.raised and heading is not None and kind in TRAFFIC_STYLE:  # one that stands across our way is as deep as it is wide
      half = abs(cos(heading)) * half + abs(sin(heading)) * TRAFFIC_STYLE[kind][0] * size
    return place(d, kind, half, EGO_Z + self.own_length * size * self.ego_scale[0], EGO_Z)

  def raised_camera(self, rect, setback):
    return self.over.camera(-14. - max(0., setback - self.framing.home) + 3.5 * self.low, 7.6 + self.lift / 2 * self.tilt - 3.6 * self.low,
                            self.horizon, rect.width / max(1., rect.height))

  def horizon_of(self, rect, setback=None):
    return self.raised_camera(rect, self.rendered_setback if setback is None else setback)[2] if self.raised else self.horizon

  def chase_camera(self, rect, setback):
    # Dolly towards the ego sprite's centre, keeping its screen anchor stable.
    # At high magnification lift the framing just enough to keep its bumper visible.
    if self.raised:
      return self.raised_camera(rect, setback)[:2]
    if self.zoom == 1. or self.compact_chase:
      return -8 - setback, 4. + self.lift * self.tilt
    depth = 9.3 + setback
    length, _, height = self.ego_scale
    half = 1.3 * (.75 * height + .25 * length) * self.style['vehicle_size']/100 * 200/256
    half *= rect.width * .45 / max(1., rect.height)
    camera_height = half + (4. - half)/self.zoom
    limit = (450*(.97-self.style['vehicle_y']/100)-self.horizon)*depth/(740*self.zoom)
    return EGO_Z-depth/self.zoom, min(camera_height + self.lift * self.tilt, limit)

  def world_camera(self, rect, setback):
    """The projection of geometry()'s lane layer for arrays of (x, z, height)."""
    camera_z, camera_height = self.chase_camera(rect, setback)
    left, top, horizon = self.style['lane_x'] / 100, self.style['lane_y'] / 100, self.horizon_of(rect, setback)
    heights = self.over.heights if self.raised else 1.

    def to_screen(points):
      scale = 740 / (points[..., 1] - camera_z)
      return np.stack((rect.x + rect.width * ((435 + points[..., 0] * scale) / 1000 + left),
                       rect.y + rect.height * ((horizon + (camera_height - heights * points[..., 2]) * scale) / 450 + top)), axis=-1)
    return camera_z + 1.0, camera_z, to_screen

  def geometry(self, rect, model, radar, car_ok=False, lamps=(False, False, False), rear=(), objects=(), model_only=False, *, setback=None,
               lane_codes=(), detailed=False, now=None):
    v = self.style
    raised = self.raised and not model_only
    self.solids, self.own, self.solid_signals, self.close_faces = [], None, [], []
    close_view = self.compact_chase and not model_only
    real = self.real_shown and not model_only
    continued = self.lane_markings.update(model if close_view else None)
    self.opening = road_opening(model) if (model_only or close_view) and model is not None else None
    faces = []
    self.accents = accents = []  # (how many faces lie below it, what to draw)

    # Standalone snapshots frame their observations. The live view supplies its session framing.
    if setback is None:
      setback = self.COMPACT_SETBACK if close_view else rear_setback([(self.placed(z, 'car') - RADAR_TO_CAMERA, x) for z, x in rear])
    camera_z, camera_height = self.chase_camera(rect, setback)
    horizon = self.horizon_of(rect, setback)
    heights = self.over.heights if raised else 1.
    near_z = camera_z + 1.0

    def screen_xy(layer, x, z, height):
      scale = 740 / (z - camera_z)
      return (rect.x + rect.width * ((435 + x * scale) / 1000 + v[layer + '_x'] / 100),
              rect.y + rect.height * ((horizon + (camera_height - heights * height) * scale) / 450 + v[layer + '_y'] / 100))

    def project(layer, x, z, height):
      return rl.Vector2(*screen_xy(layer, x, z, height))

    ego_z = EGO_Z
    ego_rect = None
    size = v["vehicle_size"] / 100
    length, width, height = self.ego_scale
    if car_ok:
      anchor = project('vehicle', 0., ego_z, 0.)
      if self.vehicle_texture is not None and self.vehicle_texture.id:
        scale = rect.width / 1000 * 740 / (ego_z - camera_z) * size * 2.6
        w, h = scale * width, scale * 200 / 256 * (.75 * height + .25 * length)
        ego_rect = rl.Rectangle(anchor.x - w/2, anchor.y - h, w, h)
      else:
        left = project('vehicle', -1.12 * size * width, ego_z, 0.).x
        top = project('vehicle', 0., ego_z + 4 * size * length, 1.45 * size * height).y
        ego_rect = rl.Rectangle(left, top, 2 * (anchor.x - left), anchor.y - top)

    def face(layer, points, color):
      if not all(isfinite(x) and isfinite(z) and isfinite(h) for x, z, h in points):
        return
      if any(z < near_z for _, z, _ in points):
        clipped = []
        a = points[-1]
        for b in points:
          if (a[1] < near_z < b[1]) or (b[1] < near_z < a[1]):
            t = (near_z - a[1]) / (b[1] - a[1])
            clipped.append((a[0] + t * (b[0] - a[0]), near_z, a[2] + t * (b[2] - a[2])))
          if b[1] >= near_z:
            clipped.append(b)
          a = b
        if len(clipped) < 3:
          return
        points = clipped
      # Retain one packed float32 fan for all redraws of this geometry.
      coords = [screen_xy(layer, x, z, y) for x, z, y in points]
      vertices = rl.ffi.new("Vector2[]", coords)
      a, b, c = vertices[0], vertices[1], vertices[2]
      if (b.x - a.x) * (c.y - a.y) > (b.y - a.y) * (c.x - a.x):
        coords.reverse()
        vertices[0:len(vertices)] = coords
      faces.append((vertices, color))

    def ribbon(layer, samples, width, alpha, rgb=None, offset=0., low=0.):
      # z >= 0 is in front of the near plane. Share both edge vertices
      # with the next segment; start a fresh strip across gaps or reversals.
      half = width * v[layer + '_size'] / 200
      rgb = v[layer + '_color'] if rgb is None else rgb
      if layer == 'lane' and night < 1 and min(rgb >> 16 & 255, rgb >> 8 & 255, rgb & 255) > 180:
        rgb = mix(scene_ground.LINE, rgb, night)  # white paint on the light road of the day
      color = tint(rgb, alpha=alpha)
      coords = []
      last = low - 1.

      def flush():
        if len(coords) >= 4:
          faces.append(RoadStrip(rl.ffi.new('Vector2[]', coords), color))
        coords.clear()

      for z, x in samples:
        if not (low <= z <= 110 and abs(x) <= 30):
          flush()
          last = low - 1.
          continue
        if z <= last:
          flush()
        coords.append(screen_xy(layer, x + offset - half, z, 0))
        coords.append(screen_xy(layer, x + offset + half, z, 0))
        last = z
      flush()

    night = 1. if model_only else self.light.value
    junction_visible = close_view and self.opening and any(
      self.opening[0]-2 <= arm[0][1] <= self.opening[1]+2 for arm in self.junction if arm)
    if model_only or (junction_visible and not real):
      for arm in self.junction:
        for (x1,z1), (x2,z2) in zip(arm, arm[1:]):
          if max(z1,z2) < 0:
            continue
          if z1 < 0:
            x1, z1 = x1+(x2-x1)*(-z1)/(z2-z1), 0.
          if z2 < 0:
            x2, z2 = x2+(x1-x2)*(-z2)/(z1-z2), 0.
          span = hypot(x2-x1, z2-z1)
          if span < .01:
            continue
          # Map centerline ribbons have illustrative width independent of observed road edges.
          dx, dz = 2.2*(z2-z1)/span, -2.2*(x2-x1)/span
          face('lane', [(x1-dx,z1-dz,0),(x1+dx,z1+dz,0),(x2+dx,z2+dz,0),(x2-dx,z2-dz,0)], tint(0x576B82))
    road_color = tint(mix(*scene_ground.ROAD, night))
    if model is not None:
      if (self.tilt or raised and self.over.way) and not real and not model_only:
        rear_road = max(-REAR_ROAD, near_z)
        # The view reaches behind the car, where nothing is measured: continue the lane positions beside it.
        sides = [(e.x[0], e.y[0]) for e, std in zip(model.roadEdges, getattr(model, 'roadEdgeStds', ()), strict=False)
                 if 0 <= std < .5 and len(e.x) and abs(e.y[0]) <= 30]
        if len(sides) == 2 and sides[0][1] < sides[1][1] and max(sides[0][0], sides[1][0]) < 5:
          (zl, xl), (zr, xr) = sides
          face('lane', [(xl, rear_road, 0), (xr, rear_road, 0), (xr, max(zr, 0), 0), (xl, max(zl, 0), 0)], road_color)
          for z, x in sides:
            ribbon('lane', ((rear_road, x), (max(z, .1), x)), .09, 85, low=rear_road)
        for line, prob in zip(model.laneLines, model.laneLineProbs, strict=False):
          if prob > .5 and len(line.x) and line.x[0] < 5:
            ribbon('lane', ((rear_road, line.y[0]), (max(line.x[0], .1), line.y[0])), .12, 90, low=rear_road)
      stds = getattr(model, 'roadEdgeStds', ())
      if not real and len(stds) == 2 and len(model.roadEdges) == 2 and all(0 <= s < .5 for s in stds):
        left, right = model.roadEdges
        previous = None
        for zl, xl, zr, xr in zip(left.x, left.y, right.x, right.y):
          if not (0 <= zl <= 110 and 0 <= zr <= 110 and -30 <= xl < xr <= 30):
            previous = None
            continue
          pair = [(xl, zl, 0), (xr, zr, 0)]
          if previous and zl > previous[0][1] and zr > previous[1][1]:
            in_opening = self.opening and self.opening[0] <= (zl + zr) / 2 <= self.opening[1]
            face("lane", previous + pair[::-1], tint(0x3C6266) if in_opening else road_color)
          previous = pair
      if not model_only and not real:
        for side, edge, solid in zip((-1, 1), getattr(model, 'roadEdges', ()), self.sides.update(model), strict=False):
          beside = scene_ground.ground(edge, side, solid, near_z + .5, camera_z, partial(screen_xy, 'lane'),
                                       mix(*scene_ground.GROUND, night), mix(*scene_ground.CURB, night))
          if beside is not None:
            accents.append((len(faces), beside))
      if raised and not real and self.slot.value is not None:
        self.draw_lane_beside(face, night)
      guides = {i for i, p in enumerate(model.laneLineProbs) if p > .5}
      guides.update(4+i for i, std in enumerate(getattr(model, "roadEdgeStds", ())) if 0 <= std < .5)
      strokes = ()
      if close_view:
        strokes = (lane_change_paint(self.paint, model, guides) if changing_lanes(model)
                   else tuple(s for s in self.paint if s[0] in guides))
      painted = {idx for idx, _, _ in strokes}
      typed = set()
      for edge, std in zip(getattr(model, "roadEdges", ()), getattr(model, "roadEdgeStds", ())):
        if 0 <= std < 0.5 and not real:
          ribbon("lane", zip(edge.x, edge.y), 0.09, 85)
      source_y = model.position.y
      path_y = self.lane_change_path.lateral(model, model.position.x, source_y)
      flowing = rainbow_road(model.position.x, path_y, 1.65 * v['path_size'] / 200, camera_z,
                             lambda x, z: screen_xy('path', x, z, 0.)) if self.rainbow else None
      if flowing is not None:
        faces.append(flowing)
      elif model_only:
        ribbon("path", zip(model.position.x, path_y, strict=False), 1.65, 132)
      else:
        chosen = v['path_color'] if v['path_color'] != PATH_COLOR else scene_ground.BEAM_ON if self.steering else scene_ground.BEAM_OFF
        front = EGO_Z + (4.3 if raised else 3.4) * size * length if car_ok else near_z
        shine = scene_ground.beam(model.position.x, path_y, 1.65 * v['path_size'] / 200, front, camera_z,
                                  partial(screen_xy, 'path'), chosen,
                                  (.82 if self.steering else .5) * (1 - .74 * self.stripes.level))
        if shine is not None:
          accents.append((len(faces), shine))
        if self.stripes.level > 0 and path_y is source_y:
          self.draw_stripes(face, model.position.x, path_y, front, 1.65 * v['path_size'] / 200, chosen)
      if path_y is not source_y:
        width = .72 * v['path_size'] / 100
        for tip in np.arange(3 + (getattr(model, 'frameId', 0) % 20)*.175, min(46., model.position.x[-1]), 3.5):
          front, back = np.interp([tip, tip-1], model.position.x, path_y)
          for dx in (-width, width):
            face('path', [(front, tip, .04), (back+dx, tip-1, .04), (back+dx, tip-1.55, .04),
                          ((front+back)/2, tip-.55, .04)], tint(0xB7ECFF, alpha=190))
      if detailed and flowing is None and model_only:
        # Both edges stay inside the existing projected path band.
        for side in (-1, 1):
          ribbon('path', zip(model.position.x, path_y, strict=False), .065, 175, 0xAEF3EA, side * .79 * v['path_size'] / 100)
      for i, (line, prob) in enumerate(() if real else zip(model.laneLines, model.laneLineProbs)):
        weak = i in continued
        if not prob > .5 and not weak:
          continue
        if weak and i in painted:
          continue  # Use the measured stripe, including any gaps, at its observed position.
        code = lane_codes[i] if i < len(lane_codes) else None
        max_distance = 25. if weak else 110.
        samples = zip(line.x, line.y)
        if weak:
          samples = [(z, x) for z, x in samples if 0 <= z <= max_distance]
          # The model may still call the crossed stripe "left" after it is
          # already on the right. The OEM paint type belongs to the current side.
          if samples and ((i == 1 and samples[0][1] >= 0) or (i == 2 and samples[0][1] <= 0)):
            code = None
        alpha = 100 if weak else int(255 * min(prob, 1))
        if close_view and code is not None and 1 <= code // 10 <= 3 and code % 10 in (0, 1, 4, 5):
          typed.add(i)
          color = {1: WHITE, 2: YELLOW, 3: 0x5AB6FF}[code // 10]
          samples = list(samples)
          if code % 10 in (4, 5):
            # Only the inner stripe pattern is encoded in the OEM double-line type.
            ribbon("lane", samples, .12, alpha // 2, color, -.30 if i == 1 else .30)
          if code % 10 in (0, 5):
            curve = np.array([(z, x, 0.) for z, x in samples])
            if len(curve) >= 2 and np.isfinite(curve).all() and (np.diff(curve[:, 0]) > 0).all():
              for segment in lane_dash_segments(curve, max_distance):
                ribbon("lane", segment[:, :2], .12, alpha, color)
          else:
            ribbon("lane", samples, .12, alpha, color)
          continue
        if i not in painted:
          ribbon("lane", samples, .12, min(alpha, 125) if close_view else alpha)
      for idx, color, points in () if real else strokes:
        if idx not in typed:
          ribbon("lane", points, .16, 255, color)
    vehicles = vehicle_points(None if close_view else model, radar, () if model_only else self.corners, measured_only=close_view, with_ids=close_view,
                              standing=frozenset() if close_view else self.standing)
    if rear:
      vehicles = [p for p in vehicles if not any(abs(p[0]-d) < 2 and abs(p[1]-y) < 1.2 for d, y in rear)]
    if close_view:
      # A class change cannot move a radar return. Match camera observations once
      # each so two distinct targets in close traffic do not collapse into one.
      available = list(chain(vehicles, ((d, y, -1) for d, y in rear)))
      classified, ranged = [], []
      # Reserve measured positions before matching the remaining camera-only rows.
      for kind, d, y, *motion in sorted(objects, key=lambda row: len(row) < 5):
        if kind not in TRAFFIC_STYLE and kind != 'person':
          continue
        z = d - RADAR_TO_CAMERA
        ident = int(motion[1].split(':')[1]) if len(motion) > 1 else None
        # Fused radarState and raw radar can reach the UI at different times.
        range_slack = .35 * abs(motion[2]) if len(motion) > 2 else 0.
        # What stands beside the road tells nothing about a vehicle that happens to be as far away.
        match = min((p for p in available if abs(y-p[1]) < 1.2 and (p[2] not in self.standing if ident is None else p[2] in (-1, ident))
                     and abs(z-p[0]) < 2 + (range_slack if ident == p[2] else 0.)),
                    key=lambda p: (ident is not None and p[2] != ident, hypot(z-p[0], y-p[1])), default=None)
        if match is not None:
          available.remove(match)
          if len(motion) < 2:
            d, y = match[0] + RADAR_TO_CAMERA, match[1]
        classified.append((kind, d, y, *motion))
        ranged.append(match is not None or len(motion) > 1)
      objects = classified
      vehicles = [(z, x) for z, x, ident in available if ident not in self.standing and (z >= 0 or not behind_view(self.placed(z, 'car') - RADAR_TO_CAMERA, camera_z))]
      rear = ()
    elif objects and not raised:  # the raised view finds out itself what belongs together
      vehicles = [(d, y) for d, y in vehicles if not any(abs(d + RADAR_TO_CAMERA - od) < 2 and abs(y - oy) < 1.2 for _, od, oy, *_ in objects)]
      rear = [(d, y) for d, y in rear if not any(abs(d + RADAR_TO_CAMERA - od) < 2 and abs(y - oy) < 1.2 for _, od, oy, *_ in objects)]
    # Keep semantic labels for camera matches. Radar-only returns use a
    # generic car at the measured position, without assigning a sensor class.
    # Actors: kind, where it is drawn, right, what it needs, measured from the bumper.
    ahead = 0.  # m our own car is drawn too far ahead, everything else in front of it moves along
    if car_ok:
      ahead = ego_z + self.own_length * size * length - RADAR_TO_CAMERA
    known = [(kind, z - RADAR_TO_CAMERA, x, motion[0] if motion else None) for kind, z, x, *motion in objects
             if kind in TRAFFIC_STYLE or kind == 'person']
    sources = ['both' if row_ranged else 'camera' for (kind, *_), row_ranged in
               zip(objects, ranged if close_view else [len(row) > 4 for row in objects], strict=True) if kind in TRAFFIC_STYLE or kind == 'person']
    known.extend(('car', z, x, None) for z, x in chain(vehicles, rear) if isfinite(x) and isfinite(z))
    sources += ['radar'] * (len(known) - len(sources))
    if real and model is not None:
      # A lead of the driving model that nothing else reports. Its picture would lie flat on the road.
      for lead in model.leadsV3:
        if lead.prob > .5 and len(lead.x) and len(lead.y):
          d, x = lead.x[0] - RADAR_TO_CAMERA, lead.y[0]
          if 1 < d < 70 and not any(abs(x - b) < 1.6 and abs(d - a) < 3 + .25 * d for _, a, b, _ in known):
            known.append(('car', d, x, None))
    opacity, moving, hints = [1.] * len(known), [False] * len(known), [(0., 0., 0., 0.)] * len(known)
    if raised and now is not None:
      path = None
      if model is not None and len(model.position.x) > 1:
        def path(d):
          return float(np.interp(d + RADAR_TO_CAMERA, model.position.x, model.position.y))
      speed, turn = self.lot_motion or (None, 0.)
      rows = self.steady.update([(*row, source) for row, source in zip(known, sources, strict=True)], now, speed, turn, path, self.cause)
      hints = [(o.still, o.mark, o.line, o.way) for o in self.steady.shown]
      known, opacity, moving = [row[:4] for row in rows], [row[4] for row in rows], [row[5] + self.speed > 2. for row in rows]
    self.free, parked = [], {}
    if not real and now is not None and self.lot_motion is not None:
      standing = [i for i, row in enumerate(known) if row[0] != 'person' and not moving[i]]
      rows, drawn = self.lot.arrange(self.spaces, [(known[i][0], known[i][1] + RADAR_TO_CAMERA, *known[i][2:]) for i in standing], now, *self.lot_motion)
      self.draw_spaces(face, ahead, rows, night)
      parked = {standing[i] for i in drawn}
    self.seen_vehicles = tuple((d + RADAR_TO_CAMERA, x, *((.35, 1.8, .4) if kind == 'person' else TRAFFIC_STYLE[kind][:3])) for kind, d, x, _ in known if d > 0)
    if parked:
      known, opacity, moving, hints = ([value for i, value in enumerate(values) if i not in parked] for values in (known, opacity, moving, hints))
    actors = [(kind, self.placed(d, kind, heading) if car_ok else d + RADAR_TO_CAMERA, x, heading, d) for kind, d, x, heading in known]
    if not real and now is not None and self.lot_motion is not None:  # in the middle of their spaces
      for row in rows.values():
        if row.vehicle is not None:
          kind, z, x, heading = row.vehicle
          actors.append((kind, z + ahead, x, heading, z - RADAR_TO_CAMERA))
          opacity.append(1.)
          moving.append(False)
          hints.append((1., 0., 0., 0.))
    if raised:
      for (kind, z, x, heading, d), shown, rides, (still, mark, line, way) in zip(actors, opacity, moving, hints, strict=True):
        if z > near_z - 2.:
          pose = self.headings.at(d, x) if heading is None and kind != 'person' else heading
          self.solids.append((kind, z, x, pose, shown, size, rides, still))
          half = scene_models.LENGTH[kind] / 2 * size
          if self.show_around and mark <= .02:
            scene_surroundings.draw_taken(face, z, x, pose or 0., half, (TRAFFIC_STYLE[kind][0] if kind in TRAFFIC_STYLE else .4) * size, shown, night)
          if line > 1.5 and not real:
            self.draw_way(face, z, x, way, half, line, shown, night)
          if mark > .02:
            self.draw_mark(face, z, x, pose or 0., half, (TRAFFIC_STYLE[kind][0] if kind in TRAFFIC_STYLE else .4) * size, mark * shown)
      actors = []
      if self.show_around and self.around is not None and car_ok:
        scene_surroundings.draw_still(face, self.around['still'], ahead, near_z, night, [row[1:3] for row in self.solids])
        if self.around['hold']:
          scene_surroundings.draw_hold(face, self.around['hold'], model, ahead, near_z, night)
      if self.slot.value is not None and not real and car_ok:
        self.draw_slot(face, ahead, night)
      if car_ok and not real:
        self.draw_zones(face, ahead, near_z, model)
        below = len(faces)
        self.draw_close(face, ego_z, size, width, length, night)
        self.close_faces = faces[below:]  # on top of the vehicles, the one ahead stands right where they are
        del faces[below:]
      if car_ok and now is not None:
        self.keep_apart(ego_z, size, width, length, now)
    actors = [row for row in actors if row[1] >= near_z]
    signals, above = () if model_only else self.signals, []
    for signal in signals:
      if not isinstance(signal, SignalDirection):
        z, x, *attributes = signal
        if raised and self.over.part > .5:  # it stands too far ahead for the view from above
          _, horizontal, color, fraction = attributes
          above.append(SignalDirection('hud', min(.7, max(.3, .5 + x / 60)), .17, horizontal, color, fraction))
          continue
        if raised:
          self.solid_signals.append((z + ahead, x, *attributes))
          continue
        actors.append(('signal', z + ahead, x, attributes, 0.))
    # Draw bounded ROAD depth samples behind classified actors. Never turn an interval into a solid obstacle.
    for z, x, up in () if real else self.surface_points:
      r = max(.034, z*.004)
      z += ahead
      face('vehicle', [(x-r, z, up-r), (x+r, z, up-r), (x+r, z, up+r), (x-r, z, up+r)], tint(0x168F98, alpha=165))
    for a, x, h, b, y, k in () if real else self.surface_bands:
      a, b = a + ahead, b + ahead
      face('vehicle', [(x-.035, a, h), (x+.035, a, h), (y+.035, b, k), (y-.035, b, k)], tint(0x9C78CA, alpha=145))
    actors.extend(('occupancy', z + ahead, x, up, 0.) for z, x, up in (() if real else self.cells))
    actors.extend(('stop sign', d + ahead, x, None, 0.) for d, x in self.signs if d + ahead >= near_z)
    if car_ok:
      if raised:
        q = self.squeeze
        shape = size * width * (1 - q.slim), size * height, size * length * (1 - q.short)
        self.own = (ego_z + q.along, self.own_car, shape, v['vehicle_color'] if self.chosen_paint is None else self.chosen_paint, lamps, q.side)
      else:
        actors.append(('ego', ego_z, 0.0, None, 0.))
      if lamps[0] and not model_only and not raised:
        accents.append((len(faces), scene_ground.brake_glow(ego_z, .94 * size * width, partial(screen_xy, 'vehicle'))))
    for kind, z, x, attribute, measured in sorted(actors, key=lambda item: -item[1]):
      if kind == 'signal':
        draw_signal_head(face, z, x, *attribute, camera_z)
        continue
      if kind == 'stop sign':
        lettering = scene_ground.stop_sign(face, screen_xy, z, x, night)
        accents.append((len(faces), lettering))
        continue
      if kind == 'occupancy':
        # Estimated front surfaces on a one-metre grid.
        top, low = attribute + 0.5, attribute - 0.5
        face('vehicle', [(x - 0.5, z - 0.5, low), (x + 0.5, z - 0.5, low), (x + 0.5, z - 0.5, top), (x - 0.5, z - 0.5, top)], tint(0xCC9D5C, alpha=100))
        face('vehicle', [(x - 0.5, z - 0.5, top), (x + 0.5, z - 0.5, top), (x + 0.5, z + 0.5, top), (x - 0.5, z + 0.5, top)], tint(0xE8BD81, alpha=135))
        continue
      if kind != 'ego':
        draw_detected(face, kind, z, x, attribute, v["vehicle_size"] / 100, camera_z, volume=not model_only,
                      pose=self.headings.at(measured, x) if kind != 'person' and not model_only else None)
        continue

      def panel(vertices, color):
        face("vehicle", [(x + a * size * width, z + b * size * length, y * size * height) for a, b, y in vertices], color)

      body = v["vehicle_color"]
      if self.vehicle_texture is not None and self.vehicle_texture.id:
        art = self.ego_art
        source = rl.Rectangle(256, art * 200, 256, 200)
        destination = ego_rect
        w, h = destination.width, destination.height
        faces.append(VehicleStamp(source, destination, tint(body)))
        if any(lamps):
          brake, left, right = lamps
          anchors = EGO_LAMPS[art]

          def strip(center_x, center_y, half_width, color):
            points = [(center_x + dx, center_y + dy) for dx, dy in
                      ((-half_width, -2), (-half_width, 3), (half_width, 3), (half_width, -2))]
            vertices = rl.ffi.new("Vector2[]", [(destination.x + a*w/256, destination.y + b*h/200) for a, b in points])
            faces.append((vertices, tint(color)))

          if brake:
            strip(118, anchors.high_stop_y, 13, 0xFF3434)
          for side, indicator in ((-1, left), (1, right)):
            if brake:
              strip(118 + side * 58, anchors.rear_y, 10, 0xFF3434)
            if indicator:
              strip(118 + side * 73, anchors.rear_y, 5, 0xFFB020)
              strip(118 + side * (118 - anchors.mirror_x), anchors.mirror_y, 5, 0xFFB020)
        continue
      else:
        panel([(-0.93, 0, 0.16), (0.93, 0, 0.16), (0.94, 0, 0.82), (-0.94, 0, 0.82)], tint(body, 0.75))
        panel([(-0.94, 0, 0.82), (0.94, 0, 0.82), (0.88, 4, 0.76), (-0.88, 4, 0.76)], tint(body))
        side = 1 if x < 0 else -1
        panel([(side * 0.93, 0, 0.16), (side * 0.9, 4, 0.16), (side * 0.88, 4, 0.76), (side * 0.94, 0, 0.82)], tint(body, 0.62))
        panel([(-0.84, 0.4, 0.83), (0.84, 0.4, 0.83), (0.69, 1.3, 1.45), (-0.69, 1.3, 1.45)], tint(0x304451))
        panel([(-0.69, 1.3, 1.45), (0.69, 1.3, 1.45), (0.67, 2.7, 1.45), (-0.67, 2.7, 1.45)], tint(body, 0.94))
        for sign in (-1, 1):
          panel([(sign * a, 2.36, h) for a, h in ((0.79, 0.93), (1.08, 0.91), (1.12, 1.06), (0.87, 1.10))], tint(body, 0.65))
      if any(lamps):
        brake, left, right = lamps
        if brake:
          panel([(-0.23, 1.28, 1.38), (0.23, 1.28, 1.38), (0.23, 1.28, 1.45), (-0.23, 1.28, 1.45)], tint(0xFF3434))
        for sign, indicator in ((-1, left), (1, right)):
          if brake:
            panel([(sign * a, 0, h) for a, h in ((0.34, 0.52), (0.71, 0.52), (0.71, 0.69), (0.34, 0.69))], tint(0xFF3434))
          if indicator:
            panel([(sign * a, 0, h) for a, h in ((0.73, 0.52), (0.92, 0.52), (0.92, 0.69), (0.73, 0.69))], tint(0xFFB020))
            panel([(sign * a, 2.35, h) for a, h in ((0.88, 0.94), (1.09, 0.94), (1.09, 1.04), (0.88, 1.04))], tint(0xFFB020))
    for signal in (*signals, *above[:3]):
      if isinstance(signal, SignalDirection):
        draw_signal_direction(faces, rect, v, signal, self.horizon)
    if not model_only and not signals and self.signal_hint:
      draw_signal_direction(faces, rect, v, SignalDirection('hud', .5, .17, *self.signal_hint), self.horizon)
    return faces

  def draw_ahead(self, rect, to_screen, metric):
    """One hint of the map at a time."""
    if self.facts.hint is not None:
      a, b, _, w = to_screen @ np.array([BESIDE, HEIGHT, STANDS, 1.])
      if w > 0:
        scene_facts.draw_hint(rect, a / w + rect.width * .035, b / w, self.facts.hint, self.font or rl.get_font_default(), metric, self.translate)
    elif self.signal_distance is not None:
      self.draw_signal_distance(rect, to_screen, metric)

  def draw_signal_distance(self, rect, to_screen, metric):
    """How far the next traffic light is, beside it or where it will come up. The three grey lamps say: only the place is known."""
    from openpilot.system.ui.lib.text_measure import measure_text_cached
    row = next((r for r in self.solid_signals if r[2] == HEIGHT), None)
    z, x = row[:2] if row is not None else (STANDS, BESIDE)
    a, b, _, w = to_screen @ np.array([x, HEIGHT, z, 1.])
    if not w > 0:
      return
    text, size = told(self.signal_distance, metric), max(13, round(rect.height * .062))
    font, tone = self.font or rl.get_font_default(), .9
    width, pad = measure_text_cached(font, text, size).x, size * .5
    lamps = 0. if row is not None else size * 1.7
    high = size * 1.5
    left = min(max(a / w + rect.width * .035, rect.x + rect.width * .3), rect.x + rect.width * .82 - width - lamps - 2 * pad)
    top = max(rect.y + rect.height * .02, min(b / w - high / 2, rect.y + rect.height * .5))
    rl.draw_rectangle_rounded(rl.Rectangle(left, top, width + lamps + 2 * pad, high), 1., 8, tint(0x33424F, alpha=round(255 * tone)))
    for i in range(3 if lamps else 0):
      rl.draw_circle_v(rl.Vector2(left + pad + size * (.2 + .46 * i), top + high / 2), size * .18, tint(0x8C9AA6))
    rl.draw_text_ex(font, text, rl.Vector2(left + pad + lamps, top + (high - size) / 2), size, 0, rl.WHITE)

  def draw_free(self, rect):
    camera_z, _ = self.chase_camera(rect, self.rendered_setback)
    from openpilot.system.ui.lib.text_measure import measure_text_cached
    font = self.font or rl.get_font_default()
    for x, z, nearest in self.free:
      if z - camera_z < 6:
        continue
      (px, py), = self.world_camera(rect, self.rendered_setback)[2](np.array([[x, z, .2]]))
      radius = max(rect.height * .016, rect.width * .74 / (z - camera_z) * .7) * (1. if nearest else .72)
      size = measure_text_cached(font, 'P', int(radius * 1.5))
      rl.draw_circle_v(rl.Vector2(px, py), radius, tint(0x2F6BFF, alpha=255 if nearest else 200))
      rl.draw_text_ex(font, 'P', rl.Vector2(px - size.x / 2, py - size.y / 2), int(radius * 1.5), 0, rl.WHITE)

  def keep_apart(self, ego_z, size, width, length, now):
    """Very close vehicles press ours a little, and no two bodies are drawn into each other."""
    dt, self.squeezed = 0. if self.squeezed is None else max(0., min(.2, now - self.squeezed)), now
    if self.park.way or not self.solids:
      self.squeeze.update((), (ego_z, ego_z + self.own_length * size * length, .94 * size * width), dt)
      return
    bodies = [(z, x, scene_models.LENGTH[kind] / 2 * scale, (TRAFFIC_STYLE[kind][0] if kind in TRAFFIC_STYLE else .3) * scale)
              for kind, z, x, _, _, scale, *_ in self.solids]
    places = self.squeeze.update(bodies, (ego_z, ego_z + self.own_length * size * length, .94 * size * width), dt)
    self.solids = [(row[0], row[1], x, *row[3:]) for row, x in zip(self.solids, places, strict=True)]

  def slot_color(self, night):
    phase = self.slot.value['phase']
    if phase == 'wait':
      return 0xFFB02E
    return mix(0x1FA06A, 0x4FE0A0, night) if phase == 'go' else mix(0x2F7FE8, 0x6FB4FF, night)

  def draw_lane_beside(self, face, night):
    """The lane that the driver may change to."""
    color, rows = self.slot_color(night), self.slot.value['lane']
    for i, ((d, a, b), (e, p, q)) in enumerate(zip(rows, rows[1:], strict=False)):
      fade = min(1., (i + 1) / 2) * (1 - i / len(rows))
      face('lane', [(a, d + RADAR_TO_CAMERA, .01), (b, d + RADAR_TO_CAMERA, .01), (q, e + RADAR_TO_CAMERA, .01), (p, e + RADAR_TO_CAMERA, .01)],
           tint(color, alpha=int((52 + 24 * night) * fade * self.slot.level)))

  def draw_zones(self, face, ahead, near_z, model):
    """Somebody is in the blind spot, the car does not say where: the place is marked instead of a vehicle."""
    for side, level in self.zones.level.items():
      if level <= 0. or self.slot.value is not None and self.slot.value['side'] == ('left' if side < 0 else 'right'):
        continue
      place = lane(model, 'left' if side < 0 else 'right') if model is not None else None
      x = sum(place(0.)) / 2 if place is not None else side * 3.4
      z, amber = max(MIDDLE + RADAR_TO_CAMERA + ahead, near_z + 3.6), 0xFFB02E
      for i, long in enumerate((3.4, 2.5, 1.6)):  # deeper towards the middle, without an outline of a vehicle
        face('vehicle', [(x + a * .42 * long, z + b * long, .03) for a, b in ((-1, -.8), (-.7, -1), (.7, -1), (1, -.8), (1, .8), (.7, 1), (-.7, 1), (-1, .8))],
             tint(amber, alpha=int((46 + 26 * i) * level)))

  def draw_close(self, face, ego_z, size, width, length, night):
    """What the parking sensors tell, and the side where a vehicle is very close."""
    long, wide, press = size * length, size * width, self.squeeze
    middle = ego_z + self.own_length * long / 2 + press.along

    def strip(rows, color, alpha):
      points = [[(press.side + y * wide, middle + x * long, .03) for x, y in row] for row in rows]
      for a, b in zip(points, points[1:], strict=False):
        face('vehicle', [a[0], a[1], b[1], b[0]], tint(color, alpha=alpha))
    self.close.draw(strip, night > .5)

  def draw_slot(self, face, ahead, night):
    """Outline of a car where one has room."""
    value, color = self.slot.value, self.slot_color(night)
    s, c, z, x = sin(value['heading']), cos(value['heading']), value['ahead'] + RADAR_TO_CAMERA + ahead, value['right']
    def at(r, w):
      return x + s * r + c * w, z + c * r - s * w, .03
    outer, inner = slot_outline(2.35, 1.0), slot_outline(2.35 - .15, 1.0 - .15)
    face('vehicle', [at(r, w) for r, w in inner], tint(color, alpha=int(48 * self.slot.level)))
    for i in range(len(outer)):
      j = (i + 1) % len(outer)
      face('vehicle', [at(*outer[i]), at(*outer[j]), at(*inner[j]), at(*inner[i])], tint(color, alpha=int(240 * self.slot.level)))
    for side in (-1, 1):  # mirrors
      face('vehicle', [at(.62, side * 1.0), at(.62, side * 1.22), at(.44, side * 1.22), at(.44, side * 1.0)], tint(color, alpha=int(240 * self.slot.level)))

  def draw_stripes(self, face, xs, ys, front, half, color):
    """The path while the car brakes: arrow stripes instead of a plain band, closer together the harder it brakes."""
    end = min(front + 40., xs[-1] if len(xs) else 0.)
    for tip in self.stripes.tips(front + .9, end):
      thick = .42 * self.stripes.spacing
      point, side = np.interp([tip, tip - .9], xs, ys)
      alpha = int(245 * self.stripes.level * min(1., (tip - front) / 1.5) * (1 - ((tip - front) / (end - front)) ** 2))
      if alpha <= 0:
        continue
      for s in (-1, 1):
        face('path', [(point, tip, .03), (side + s * half, tip - .9, .03), (side + s * half, tip - .9 - thick, .03), (point, tip - thick, .03)],
             tint(color, alpha=alpha))

  def draw_way(self, face, z, x, way, half, line, shown, night):
    """Where a vehicle goes that moves over ground."""
    s, c = sin(way), cos(way)
    color, d = mix(0x2C86C8, 0x5BC8FF, night), half + .5
    while d < half + line:
      a, b = d, min(d + 1., half + line)
      fade = 1 - (d - half) / (line + 1.)
      face('vehicle', [(x + s * r + c * w, z + c * r - s * w, .03) for r, w in ((a, -.13), (a, .13), (b, .13), (b, -.13))],
           tint(color, alpha=int(230 * fade * shown)))
      d += 1.8

  def draw_mark(self, face, z, x, pose, half, width, strength):
    """A frame on the road around the vehicle we brake for, or that crosses our way."""
    s, c = sin(pose), cos(pose)
    def corner(r, w):
      return x + s * r + c * w, z + c * r - s * w, .025
    a, b, t = half + .45, width + .4, .2
    face('vehicle', [corner(-a, -b), corner(-a, b), corner(a, b), corner(a, -b)], tint(0xFFB02E, alpha=int(46 * strength)))
    for r0, r1, w0, w1 in ((-a - t, -a, -b - t, b + t), (a, a + t, -b - t, b + t), (-a, a, -b - t, -b), (-a, a, b, b + t)):
      face('vehicle', [corner(r0, w0), corner(r0, w1), corner(r1, w1), corner(r1, w0)], tint(0xFFB02E, alpha=int(235 * strength)))

  def draw_spaces(self, face, ahead, rows, night):
    """Parking spaces. Blue: free as far as the cameras saw, the nearest one filled."""
    line = mix(0x6F767D, 0x9AA3AB, night)
    for row in sorted(rows.values(), key=lambda row: (row.state == FREE, row.state == NEAREST)):
      here, free = row.state == NEAREST, row.state in (NEAREST, FREE)
      points = [(y, x + ahead) for x, y in row.corners]
      if free:
        self.free.append((sum(x for x, _ in points) / 4, sum(z for _, z in points) / 4, here))
      face('lane', [(x, z, .01) for x, z in points], tint(0x2F6BFF if free else line, alpha=95 if here else 42 if free else 22 if row.state == TAKEN else 45))
      for (x0, z0), (x1, z1) in zip(points, points[1:] + points[:1], strict=True):
        span = hypot(x1 - x0, z1 - z0)
        if span > .1:
          a, b = .07 * (z1 - z0) / span, .07 * (x1 - x0) / span
          face('lane', [(x0 - a, z0 + b, .02), (x0 + a, z0 - b, .02), (x1 + a, z1 - b, .02), (x1 - a, z1 + b, .02)],
               tint(0x3F7BFF if free else line, alpha=255 if here else 190 if free else 165 if row.state == TAKEN else 210))

  def update_map(self, state, now, *, split=False):
    sm = state.sm
    if not fresh(state, "navInstructionCarrot", 2, now) or not sm.valid["navRoute"] or not sm["navRoute"].carrotRouteId:
      return False
    if split and (not fresh(state, "navRoute", 5, now) or len(sm["navRoute"].coordinates) < 2 or
                  sm.logMonoTime["navInstructionCarrot"] < sm["navRoute"].carrotRouteId):
      return False
    from openpilot.selfdrive.navigation.preview import WEB_DEMAND_PATH

    if now >= self.next_demand:
      self.next_demand = now + 1
      try:
        WEB_DEMAND_PATH.touch()
      except OSError:
        return False
    if self.map_input is None:
      from openpilot.selfdrive.navigation.map_client import MapInput

      self.map_input = MapInput()
    source = self.map_input
    source.receive(now)
    if source.image is None or source.route_time != sm["navRoute"].carrotRouteId or not 0 <= now - source.image_time < (1.5 if split else 0.5):
      return False
    if self.texture is None or self.image_time != source.image_time:
      import numpy as np
      from openpilot.selfdrive.navigation.renderer import ROUTE_INTENSITY

      if self.texture is None:
        image = rl.gen_image_color(256, 256, rl.BLACK)
        self.texture = rl.load_texture_from_image(image)
        rl.unload_image(image)
        if not self.texture.id:
          self.texture = None
          return False
      pixels = np.empty((256, 256, 4), dtype=np.uint8)
      pixels[:, :, :3] = source.image[:, :, None]
      pixels[:, :, 3] = 255
      if split:
        pixels[source.image == 0, :3] = (18, 25, 34)
        pixels[source.image == 255, :3] = (155, 170, 186)
      rgb = self.style["map_color"]
      pixels[source.image == ROUTE_INTENSITY, :3] = [(rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255]
      rl.update_texture(self.texture, rl.ffi.cast("void *", rl.ffi.from_buffer(pixels)))
      self.image_time = source.image_time
    return bool(self.texture.id)

  def draw_split_map(self, rect):
    rl.draw_rectangle_rec(rect, rl.Color(18, 25, 34, 255))
    side = min(rect.width, rect.height)
    x, y = rect.x + (rect.width - side) / 2, rect.y + (rect.height - side) / 2
    rl.draw_texture_pro(self.texture, rl.Rectangle(0, 0, 256, 256), rl.Rectangle(x, y, side, side), rl.Vector2(0, 0), 0, rl.WHITE)
    rl.draw_line_ex(rl.Vector2(rect.x, rect.y), rl.Vector2(rect.x, rect.y + rect.height), 2, rl.Color(71, 85, 101, 255))
    size = max(10, int(rect.height * .028))
    bottom = int(rect.y + rect.height)
    rl.draw_rectangle(int(rect.x), bottom - size - 6, int(rect.width), size + 6, rl.Color(18, 25, 34, 210))
    rl.draw_text("© OpenStreetMap", int(rect.x + 6), bottom - size - 3, size, rl.WHITE)

  def draw_map(self, rect, state, now):
    if not self.update_map(state, now):
      return
    v = self.style
    side = min(rect.width * 0.31, rect.height * 0.48) * v["map_size"] / 100
    x = rect.x + rect.width * (0.805 + v["map_x"] / 100) - side / 2
    y = rect.y + rect.height * (128 / 450 + v["map_y"] / 100) - side / 2
    rl.draw_texture_pro(self.texture, rl.Rectangle(0, 0, 256, 256), rl.Rectangle(x, y, side, side), rl.Vector2(0, 0), 0, rl.WHITE)
    rl.draw_text("© OpenStreetMap", int(x), int(y + side), max(9, int(rect.height * 0.028)), rl.WHITE)


def lead_distance(state, now):
  if fresh(state, 'radarState', .5, now):
    radar = state.sm['radarState']
    if radar.leadOne.status and 0 < radar.leadOne.dRel <= 150 and not any(
      getattr(radar.radarErrors, name) for name in ('canError', 'radarFault', 'wrongConfig', 'radarUnavailableTemporary')
    ):
      return radar.leadOne.dRel
  return None


@guarded
def slot_outline(half, wide, corner=.6):
  """A rectangle with round corners, (along, across)."""
  points = []
  for a, b, start in ((1, 1, 0), (-1, 1, 1), (-1, -1, 2), (1, -1, 3)):
    for i in range(4):
      t = (start + i / 3) * np.pi / 2
      points.append((a * (half - corner) + corner * float(np.cos(t)), b * (wide - corner) + corner * float(np.sin(t))))
  return points


def lane_suggestion(state, now):
  """Looked at ten times a second, for the road and for the words."""
  if getattr(state, '_suggester', None) is None or getattr(state, '_suggester_frame', None) != state.started_frame:
    state._suggester, state._suggester_frame, state._suggester_due = LaneSuggester(), state.started_frame, 0.
  if now >= state._suggester_due or now < state._suggester_due - 1.:
    state._suggester_due = now + .1
    state._suggester.update(state.sm, now, rear_sensed=senses_rear(getattr(state, 'CP', None)),
                            enabled=getattr(state, 'suggest_lane_change', True), turn_near=turn_near(state.sm, now),
                            style=getattr(state, 'driving_style', None))
  return state._suggester.value


def draw_scene_instruments(rect, state, hud, *, pane=None, scene=None, **shown):
  """The numbers, signs and messages over the scene. Returns whether a lane message is shown."""
  from openpilot.selfdrive.ui.device_design import caption
  from openpilot.selfdrive.ui.onroad import scene_hud
  from openpilot.system.ui.lib.multilang import tr

  now = time.monotonic()
  if getattr(state, 'scc_monitor_frame', None) != state.started_frame or not hasattr(state, 'scc_monitor'):
    state.scc_monitor = SccLeadMonitor()
    state.scc_monitor_frame = state.started_frame
  data = driving_intent(state.sm, now, state.started_frame, scc_monitor=state.scc_monitor)
  data['suggestion'] = suggestion_text(lane_suggestion(state, now), getattr(state, 'auto_lane_change', False) and scene is not None and scene.facts.motorway)
  data['mapLimitKph'] = scene.facts.limit if scene is not None else None
  if scene is not None:
    shown.setdefault('night', scene.night)
    shown.setdefault('lead', lead_distance(state, now))
    shown['seen'] = shown.get('seen') or scene.signal_seen
    shown['around'] = scene.around if scene.show_around else None
    shown.update(rear=scene.far_rear, credit=bool(scene.world.runs and not scene.real_shown))
  s = scene_hud.scale(rect)
  lane = hud.draw(rect, state, data, pane=pane, **shown)

  if (getattr(state, 'usbgpu_active', False) and not getattr(state, 'local_fallback', False)
      and fresh(state, 'modelV2', .15, now) and str(state.sm['modelV2'].visionCompute) == 'usbGpu'
      and str(state.sm['modelV2'].actionModelSource) == 'usbGpu'
      and fresh(state, 'selfdriveState', .3, now) and state.sm['selfdriveState'].alertSize == 'none'):
    from openpilot.selfdrive.ui.onroad.scene_occupancy import camera_clock
    from openpilot.selfdrive.ui.onroad.scene_yolo_preview import read_preview
    if now >= getattr(state, '_preview_due', 0):
      state._preview = read_preview(now, camera_clock())
      state._preview_due = now + .1
    if state._preview is not None:
      # Four viewfinder corners mean the independent image observer returned
      # a fresh frame, including a valid frame without pedestrians or bikes.
      mint = tint(scene_hud.theme(shown.get('night', True)).mint)
      for dx in (0, 9):
        for dy in (0, 9):
          x, y = rect.x + rect.width - (68 - dx) * s, rect.y + rect.height - (23 - dy) * s
          rl.draw_rectangle_rounded(rl.Rectangle(x-(2*s if dx else 0), y, 4*s, 2*s), .4, 4, mint)
          rl.draw_rectangle_rounded(rl.Rectangle(x, y-(2*s if dy else 0), 2*s, 4*s), .4, 4, mint)
    if state._preview:
      label = ' · '.join(tr(kind) for kind in state._preview)
      road = pane or rect
      box = rl.Rectangle(road.x + road.width/2 - 60*s, rect.y + 54*s, 120*s, 20*s)
      rl.draw_rectangle_rounded(box, .65, 6, tint(0x081421, alpha=213))
      caption(box, label, 14*s, tint(0xC9EEE9), centered=True)
  else:
    state._preview = None
    state._preview_due = 0.
  return lane


def draw_minimal_hud(rect, state, hud, v):
  now = time.monotonic()
  small = rect.width < 1000
  if small:
    # The critical steering icon and link diagnostics retain the top row on C4.
    rail = rl.Rectangle(rect.x+10, rect.y+rect.height*.34, 102, rect.height*.60)
    rl.draw_rectangle_rounded(rail, .13, 4, tint(0x081421, alpha=240))
  else:
    rail = rl.Rectangle(rect.x, rect.y, rect.width*.22, rect.height)
    rl.draw_rectangle_rec(rail, tint(0x081421, alpha=245))

  if not fresh(state, "carState", .5, now) or not isfinite(hud.speed):
    return

  def text(value, x, y, size, color):
    rl.draw_text_ex(hud._font_display, value, rl.Vector2(x, y), max(10, int(size)), 0, tint(color))

  # Keep saved layout adjustments inside the instrument area.
  def origin(part, fraction, height):
    x = rail.x + (7 if small else 28) + v["hud_x"] + v[part+"_x"]
    y = rail.y + rail.height*fraction + v["hud_y"] + v[part+"_y"]
    return (min(max(x, rail.x+3), rail.x+rail.width*.25),
            min(max(y, rail.y+2), max(rail.y+2, rail.y+rail.height-height)))

  speed_size = min(v["speed_font"]*(.57 if small else 1.12), rail.width*.49)
  x, y = origin("speed", .025 if small else .13, speed_size*1.4)
  text(str(round(hud.speed)), x, y, speed_size, 0xF3F7F5)
  text("km/h" if state.is_metric else "mph", x, y+speed_size, speed_size*.37, 0xB7C7C1)
  if fresh(state, "selfdriveState", .5, now) and hud._engaged and hud.is_cruise_set and isfinite(hud.set_speed):
    cruise = round(hud.set_speed * (1 if state.is_metric else .621371))
    size = v["cruise_font"] * (.48 if small else .80)
    x, y = origin("cruise", .69 if small else .50, size*1.55)
    text("MAX", x, y, size*.53, 0x62E4DC)
    text(str(cruise), x, y+size*.57, size, 0xEFF7F2)
  if not small and (distance := lead_distance(state, now)) is not None:
    from openpilot.selfdrive.ui.device_design import caption
    from openpilot.system.ui.lib.multilang import tr
    x, y = origin("cruise", .70, 85)
    caption(rl.Rectangle(x-4, y, rail.width-(x-rail.x), 34), tr("Lead distance"), 26, tint(0x62E4DC))
    text(f"{distance:.0f} m", x, y+34, 43, 0xEFF7F2)
