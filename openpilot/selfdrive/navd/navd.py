#!/usr/bin/env python3
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

import openpilot.cereal.messaging as messaging
from openpilot.cereal import log

from openpilot.common.params import Params
from openpilot.common.realtime import Ratekeeper
from openpilot.selfdrive.navd.helpers import Coordinate, coordinate_from_param, maxspeed_to_ms, parse_banner_instructions
from openpilot.selfdrive.navd.offline_route import MAX_STOPS, STATE_PATH, STYLES, OfflineRouter
from openpilot.selfdrive.navd.progress import Progress
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.navigation.helpers import ParkedPosition


ARRIVED = 40.        # m from the end of the route where stopping means that we are there
PASSED = 25.         # m beyond the end
KEEP = 12 * 3600.    # s a destination is kept after it was set: a break does not end the navigation, the next day does
AT_STOP = 45.        # m
SETTLED = 150.       # m along a new route after which another one may be calculated at once again
COURSE_AGE = 20.     # s the direction of travel says something about the way the car stands
NAV_ROUTE_MAX_POINTS = 4096
TICKS = 5            # looks a second for a new destination or a finished route


def limit_route_points(points, max_points=NAV_ROUTE_MAX_POINTS):
  if max_points <= 0:
    return []
  count = len(points)
  if count <= max_points:
    return list(points)

  limited = []
  last_index = count - 1
  previous_index = -1
  for i in range(max_points):
    source_index = round(i * last_index / max(1, max_points - 1))
    if source_index == previous_index:
      continue
    limited.append(points[source_index])
    previous_index = source_index
  return limited


class RouteEngine:
  def __init__(self, sm, pm):
    self.name = "RouteEngine Instance"
    self.sm = sm
    self.pm = pm

    self.params = Params()
    self.params_memory = Params('/dev/shm/params')

    # Get last gps position from params
    self.last_position,_ = coordinate_from_param("LastGPSPosition", self.params)
    self.last_bearing = None   # direction of travel, None while it is not known
    self.course_at = -math.inf

    self.gps_ok = False
    self.localizer_valid = False
    self.position = ParkedPosition()

    self.nav_destination = None
    self.step_idx = None
    self.route = None
    self.route_geometry = None

    self.recompute_backoff = 0
    self.recompute_countdown = 0

    self.ui_pid = None
    self.progress = None
    self.moved_at = None
    self.stop_way = math.inf   # how close we came to the next stop
    self.state = None

    self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="route")
    self.pending = None
    self.pending_destination = None
    self.pending_plan = None
    self.wanted = None         # what the driver asked for last: destination, plan and points between
    self.plan = ('fast', ())   # how the driver wants to go there, and the stops still ahead
    self.resend_at = time.monotonic() + 5.
    self.offline = OfflineRouter()
    self.drop_old_destination()

  def drop_old_destination(self):
    try:
      saved = json.loads(self.params.get('NavDestination') or '{}')
      if 'time' in saved and not 0 <= time.time() - saved['time'] < KEEP:  # noqa: TID251 - over a restart
        self.params.remove('NavDestination')
        self.params.remove('NavDestinationWaypoints')
    except (ValueError, TypeError):
      pass  # recompute_route clears it

  def tell(self, state):
    """Why there is or is not a route, for the screens."""
    if state != self.state:
      cloudlog.warning(f"navd: {self.state} -> {state}")
      self.state = state
      try:
        temporary = STATE_PATH.with_suffix('.tmp')
        temporary.write_text(json.dumps({'state': state}))
        temporary.replace(STATE_PATH)
      except OSError:
        pass

  def destination_from_params(self):
    # Older pages and tools may still set one for the current drive only.
    if self.params_memory.get('NavDestinationTemporary'):
      return coordinate_from_param('NavDestinationTemporary', self.params_memory)
    return coordinate_from_param('NavDestination', self.params)

  def plan_from_params(self):
    """(style, stops as (lon, lat)) the driver chose together with the destination."""
    try:
      saved = json.loads(self.params.get('NavDestination') or '{}')
      stops = tuple((float(s['longitude']), float(s['latitude'])) for s in saved.get('stops') or [])
      if len(stops) <= MAX_STOPS and all(math.isfinite(v) for s in stops for v in s) and saved.get('route', 'fast') in STYLES:
        return saved.get('route', 'fast'), stops
    except (ValueError, KeyError, TypeError, AttributeError):
      pass
    return 'fast', ()

  def request(self):
    return self.destination_from_params()[0], self.plan_from_params(), self.params.get('NavDestinationWaypoints') or ''

  def tick(self):
    """Between two updates: take a finished route and a new wish at once. Positions and pauses are counted by update() alone."""
    try:
      finished = self.pending is not None and self.pending.done()
      if finished:
        self.poll_route()
      if self.state == 'external' or not self.gps_ok:
        return
      if self.pending is None and self.request() != self.wanted:
        self.recompute_route()
      elif not finished:
        return
      self.send_instruction()
    except Exception:
      cloudlog.exception("navd.failed_to_compute")

  def pass_stops(self):
    """A stop we were at is done: another route does not lead back to it."""
    style, stops = self.plan
    if not stops or self.route is None or self.last_position is None:
      return
    lon, lat = stops[0]
    way = self.last_position.distance_to(Coordinate(lat, lon))
    self.stop_way = min(self.stop_way, way)
    # Reached, or passed on the road beside it and driven on
    if way < AT_STOP or self.stop_way < 4 * AT_STOP and way > self.stop_way + 150.:
      try:
        saved = json.loads(self.params.get('NavDestination') or '{}')
        if self.plan_from_params() == self.plan:
          saved['stops'] = saved['stops'][1:]
          self.params.put('NavDestination', json.dumps(saved, ensure_ascii=False))
          self.plan, self.stop_way = (style, stops[1:]), math.inf
          self.wanted = self.request()  # not a new wish
      except (ValueError, KeyError, TypeError):
        pass

  def update(self):
    self.sm.update(0)

    if self.sm.updated["managerState"]:
      ui_pid = [p.pid for p in self.sm["managerState"].processes if p.name == "ui" and p.running]
      if ui_pid:
        if self.ui_pid and self.ui_pid != ui_pid[0]:
          cloudlog.warning("UI restarting, sending route")
          print("########## UI restarting, sending route")
          self.resend_at = time.monotonic() + 5.
        self.ui_pid = ui_pid[0]

    self.update_location()
    if self.resend_at and time.monotonic() >= self.resend_at:
      self.send_route()
      self.resend_at = time.monotonic() + 5.
    self.poll_route()
    # Not activeCarrot: that is also set by school zones, speed bumps and cameras that the car itself reports.
    if self.sm.valid['carrotMan'] and self.sm.alive['carrotMan'] and self.sm['carrotMan'].externalNavigation:
      if self.gps_ok:
        self.follow()  # our own route goes on afterwards if we are still on it
      self.tell('external')
      self.pm.send('navInstruction', messaging.new_message('navInstruction', valid=False))
      return
    if self.state == 'external':
      self.tell('ready' if self.route is not None else 'searching')
    try:
      if self.gps_ok:
        self.follow()
        self.pass_stops()
        self.recompute_route()
      elif not self.coast():
        self.pm.send('navInstruction', messaging.new_message('navInstruction', valid=False))
        return
      self.send_instruction()
    except Exception:
      cloudlog.exception("navd.failed_to_compute")

  def update_location(self):
    gps = self.position.update(self.sm, max_poll_gap=1.5)
    self.localizer_valid = self.gps_ok = gps is not None
    if gps is not None:
      self.last_position = Coordinate(gps.latitude, gps.longitude)
      # The bearing of a standing or slow car is noise. A route in that direction would be left at once.
      if gps.course is not None:
        self.last_bearing, self.course_at = gps.course, time.monotonic()
      elif time.monotonic() - self.course_at > COURSE_AGE:
        self.last_bearing = None

  def speed(self):
    return max(0., float(self.sm['carState'].vEgo)) if self.sm.valid['carState'] and self.sm.alive['carState'] else None

  def follow(self):
    self.moved_at = time.monotonic()
    if self.progress is not None:
      self.progress.update(self.last_position.latitude, self.last_position.longitude, self.last_bearing, self.speed() or 0.)
      if self.progress.along > SETTLED and not self.progress.lost:
        self.reset_recompute_limits()

  def coast(self):
    """In a tunnel the guidance goes on with our own speed. The destination may also be cleared there."""
    speed, now = self.speed(), time.monotonic()
    if self.progress is None or speed is None or self.moved_at is None or self.destination_from_params()[0] != self.nav_destination:
      return False
    way, self.moved_at = speed * (now - self.moved_at), now
    return self.progress.coast(way)

  def recompute_route(self):
    if self.last_position is None:
      return

    new_destination, place_name = self.destination_from_params()
    if place_name == 'External Navi':
      self.params.remove('NavDestination')
      self.params_memory.remove('NavDestinationTemporary')
      new_destination = None
    if new_destination is None:
      self.clear_route()
      self.reset_recompute_limits()
      self.tell('idle')
      return
    if not self.offline.available():
      self.tell('no_data')
      return
    request = self.request()
    if request != self.wanted:
      # Another destination, way or stop does not wait for the pause after the last attempts
      self.wanted = request
      self.reset_recompute_limits()
    should_recompute = self.should_recompute()
    if new_destination != self.nav_destination:
      if self.nav_destination is not None:
        self.clear_route()
      should_recompute = True
    elif self.route is not None and self.plan_from_params() != self.plan:
      should_recompute = True  # another way or stop was chosen, the old route stays until the new one is there

    if self.pending is None and self.recompute_countdown == 0 and should_recompute:
      self.recompute_countdown = 2**self.recompute_backoff
      # Longer and longer pauses until we follow a route for a while. With a route at hand they stay short.
      self.recompute_backoff = min(3 if self.route is not None else 6, self.recompute_backoff + 1)
      # Without a position: only what the log needs to tell why a route was asked for again
      p = self.progress
      cloudlog.warning(f"navd: new route, had one {self.route is not None}, off {p.off if p else 0}, wrong way {p.wrong if p else 0}, "
                       f"beside {p.distance if p else 0.:.0f} m, driven {p.along if p else 0.:.0f} m, pause {self.recompute_countdown} s")
      self.calculate_route(new_destination)
    else:
      self.recompute_countdown = max(0, self.recompute_countdown - 1)

  def calculate_route(self, destination):
    if self.pending is not None or not self.offline.available():
      return
    if destination != self.nav_destination:
      self.clear_route()
    language = (self.params.get('LanguageSetting') or 'en').replace('main_', '')
    waypoints = self.params.get('NavDestinationWaypoints') or ''
    try:
      middle = json.loads(waypoints) if waypoints else []
      if len(middle) > 23 or any(len(p) != 2 or not all(math.isfinite(v) for v in p) or abs(p[0]) > 180 or abs(p[1]) > 85.05112878 for p in middle):
        return
    except (ValueError, TypeError):
      return
    self.pending_plan = self.plan_from_params()
    style, stops = self.pending_plan
    points = [(self.last_position.longitude, self.last_position.latitude), *middle, *stops, (destination.longitude, destination.latitude)]
    self.pending_waypoints = waypoints
    self.pending_destination = destination
    if self.state != 'no_route':  # asked again and again: do not flicker between the two
      self.tell('searching')
    self.pending = self.executor.submit(self.offline.route, points, self.last_bearing, language, style, bool(stops))

  def poll_route(self):
    if self.pending is None:
      if self.nav_destination is None:  # on the way the next route may be needed at any moment
        self.offline.rest()
      return
    if not self.pending.done():
      return
    response = self.pending.result()
    self.pending = None
    destination, _ = self.destination_from_params()
    if (destination != self.pending_destination or self.plan_from_params() != self.pending_plan or (self.params.get('NavDestinationWaypoints') or '') != self.pending_waypoints):
      return
    try:
      if not response or not response.get('routes'):
        self.tell('no_route')  # asked again with a growing pause, e.g. until we are on a road
        return
      self.plan, self.stop_way = self.pending_plan, math.inf
      steps = response['routes'][0]['legs'][0]['steps']
      if not steps or len(steps) > 2048:
        raise ValueError('invalid route step count')
      geometry = []
      maxspeeds = response['routes'][0]['legs'][0].get('annotation', {}).get('maxspeed', [])
      maxspeed_idx = 0
      total = 0
      for step in steps:
        points = step['geometry']['coordinates']
        total += len(points)
        if total > 50000 or not points:
          raise ValueError('invalid route geometry size')
        converted = []
        for lon, lat in points:
          if not math.isfinite(lat) or not math.isfinite(lon) or abs(lat) > 85.05112878 or abs(lon) > 180:
            raise ValueError('invalid route coordinate')
          coord = Coordinate(lat, lon)
          if maxspeed_idx < len(maxspeeds):
            speed = maxspeeds[maxspeed_idx]
            if 'speed' in speed and speed.get('unit') in ('km/h', 'mph'):
              coord.annotations['maxspeed'] = maxspeed_to_ms(speed)
          maxspeed_idx += 1
          converted.append(coord)
        maxspeed_idx -= 1
        for key in ('distance', 'duration'):
          if not math.isfinite(float(step[key])) or step[key] < 0:
            raise ValueError('invalid route distance/duration')
        geometry.append(converted)
        step.setdefault('bannerInstructions', [])
        step.setdefault('duration_typical', None)
      self.progress = Progress([[(c.latitude, c.longitude) for c in step] for step in geometry])
      self.route, self.route_geometry = steps, geometry
      self.nav_destination, self.step_idx = destination, 0
      if self.pending_waypoints:
        self.params.remove('NavDestinationWaypoints')
        self.wanted = self.request()
      self.tell('ready')
      self.send_route()
      if self.last_position is not None:
        self.progress.update(self.last_position.latitude, self.last_position.longitude, self.last_bearing)
    except (ValueError, KeyError, TypeError, IndexError):
      cloudlog.warning('navd: invalid route response')
      self.tell('no_route')

  def send_instruction(self):
    msg = messaging.new_message('navInstruction', valid=True)
    if self.step_idx is None:
      msg.valid = False
      self.pm.send('navInstruction', msg)
      return
    self.step_idx = min(self.progress.step, len(self.route) - 1)
    step = self.route[self.step_idx]
    geometry = self.route_geometry[self.step_idx]
    along_geometry = min(self.progress.in_step, step['distance'])
    distance_to_maneuver_along_geometry = step['distance'] - along_geometry

    # Banner instructions are for the following maneuver step, don't use empty last step
    banner_step = step
    if not len(banner_step['bannerInstructions']) and self.step_idx == len(self.route) - 1:
      banner_step = self.route[max(self.step_idx - 1, 0)]

    # Current instruction
    msg.navInstruction.maneuverDistance = distance_to_maneuver_along_geometry
    instruction = parse_banner_instructions(banner_step['bannerInstructions'], distance_to_maneuver_along_geometry)
    if instruction is not None:
      for k,v in instruction.items():
        setattr(msg.navInstruction, k, v)

    # All instructions
    maneuvers = []
    cumulative = np.cumsum([0.] + [float(step_i['distance']) for step_i in self.route])
    for i, step_i in enumerate(self.route):
      distance_to_maneuver = cumulative[i + 1] - cumulative[self.step_idx] - along_geometry

      instruction = parse_banner_instructions(step_i['bannerInstructions'], distance_to_maneuver)
      if instruction is None:
        continue
      # cereal's list-of-struct conversion rejects NumPy scalar distances.
      maneuver = {'distance': float(distance_to_maneuver)}
      if 'maneuverType' in instruction:
        maneuver['type'] = instruction['maneuverType']
      if 'maneuverModifier' in instruction:
        maneuver['modifier'] = instruction['maneuverModifier']
      maneuvers.append(maneuver)

    msg.navInstruction.allManeuvers = maneuvers

    # Compute total remaining time and distance
    remaining = 1.0 - along_geometry / max(step['distance'], 1)
    total_distance = step['distance'] * remaining
    total_time = step['duration'] * remaining

    if step['duration_typical'] is None:
      total_time_typical = total_time
    else:
      total_time_typical = step['duration_typical'] * remaining

    # Add up totals for future steps
    for i in range(self.step_idx + 1, len(self.route)):
      total_distance += self.route[i]['distance']
      total_time += self.route[i]['duration']
      if self.route[i]['duration_typical'] is None:
        total_time_typical += self.route[i]['duration']
      else:
        total_time_typical += self.route[i]['duration_typical']

    msg.navInstruction.distanceRemaining = total_distance
    msg.navInstruction.timeRemaining = total_time
    msg.navInstruction.timeRemainingTypical = total_time_typical

    # Posted limit of the piece of road we are on
    done = 0.
    for i, point in enumerate(geometry[:-1]):
      way = point.distance_to(geometry[i + 1])
      if along_geometry <= done + way or i == len(geometry) - 2:
        if 'maxspeed' in point.annotations:
          msg.navInstruction.speedLimit = point.annotations['maxspeed']
        break
      done += way

    # Speed limit sign type
    if 'speedLimitSign' in step:
      if step['speedLimitSign'] == 'mutcd':
        msg.navInstruction.speedLimitSign = log.NavInstruction.SpeedLimitSign.mutcd
      elif step['speedLimitSign'] == 'vienna':
        msg.navInstruction.speedLimitSign = log.NavInstruction.SpeedLimitSign.vienna

    self.pm.send('navInstruction', msg)

    # There: we stopped at the end of the route, or went on beyond it
    left, speed = self.progress.total - self.progress.along, self.speed()
    if left < ARRIVED and speed is not None and speed < .3 or left < 1. and self.progress.distance > PASSED:
      cloudlog.warning("navd: destination reached")
      self.params.remove("NavDestination")
      self.params_memory.remove('NavDestinationTemporary')
      self.clear_route()
      self.reset_recompute_limits()
      self.wanted = self.request()  # shown until the next update
      self.tell('arrived')

  def send_route(self):
    coords = []

    if self.route is not None:
      for path in self.route_geometry:
        coords.extend(c.as_dict() for c in path)

    original_count = len(coords)
    coords = limit_route_points(coords, NAV_ROUTE_MAX_POINTS)
    if original_count > len(coords):
      cloudlog.warning(f"navd route limited from {original_count} to {len(coords)} points")
      print(f"navd route limited: {original_count} -> {len(coords)}")

    #print("$$$$$$$$$$$$$$$$$$coords=",coords)
    msg = messaging.new_message('navRouteNavd', valid=True)
    msg.navRouteNavd.coordinates = coords
    self.pm.send('navRouteNavd', msg)

  def clear_route(self):
    had_route = self.route is not None or self.route_geometry is not None or self.step_idx is not None or self.nav_destination is not None
    self.route = None
    self.route_geometry = None
    self.step_idx = None
    self.progress = None
    self.nav_destination = None
    if had_route:
      self.send_route()

  def reset_recompute_limits(self):
    self.recompute_backoff = 0
    self.recompute_countdown = 0

  def should_recompute(self):
    if self.step_idx is None or self.route is None:
      return True
    # Close to the destination the car park or the other side of the road is no reason for another route
    return self.progress.lost and self.progress.total - self.progress.along > 2 * ARRIVED


def main():
  pm = messaging.PubMaster(['navInstruction', 'navRouteNavd'])
  sm = messaging.SubMaster(['managerState', 'carrotMan', 'gpsLocation', 'gpsLocationExternal', 'carState'])

  rk = Ratekeeper(TICKS, print_delay_threshold=None)
  route_engine = RouteEngine(sm, pm)
  while True:
    if rk.frame % TICKS == 0:
      route_engine.update()
    else:
      route_engine.tick()
    rk.keep_time()


if __name__ == "__main__":
  main()
