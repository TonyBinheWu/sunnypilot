import math
import random
import socket
import time
from types import SimpleNamespace as NS

import pytest

import openpilot.cereal.messaging as messaging
from openpilot.selfdrive.carrot import carrot_man
from openpilot.selfdrive.carrot.carrot_man import CarrotMan, RoutePath, get_path_after_distance, haversine


def interfaces(**found):
  return {name: [NS(family=socket.AF_INET, address=address)] for name, address in found.items()}


@pytest.mark.parametrize('route,found,expected', [
  ('192.168.1.54', dict(lo='127.0.0.1', wlan0='192.168.1.54'), '192.168.1.54'),
  ('10.64.0.9', dict(wwan0='10.64.0.9', wlan0='192.168.43.1'), '192.168.43.1'),
  ('10.64.0.9', dict(wwan0='10.64.0.9'), '10.64.0.9'),
  (None, dict(lo='127.0.0.1', wlan0='192.168.43.1'), '192.168.43.1'),
  (None, dict(lo='127.0.0.1'), None),
])
def test_our_address_needs_no_name_lookup(monkeypatch, route, found, expected):
  def lookup(*args):
    raise AssertionError('a name lookup can block for 30 seconds')
  monkeypatch.setattr(socket, 'gethostbyname', lookup)
  monkeypatch.setattr(carrot_man.psutil, 'net_if_addrs', lambda: interfaces(**found))
  man = CarrotMan.__new__(CarrotMan)
  man.get_local_ip = lambda: route
  assert man.get_device_ip() == expected


def test_a_long_wait_is_not_caught_up(monkeypatch):
  """Uploaded Sorento drive: one frame in 30 s, then 166 instead of 20 frames a second for minutes."""
  clock, frames = [100.], []
  monkeypatch.setattr(carrot_man.time, 'monotonic', lambda: clock[0])
  monkeypatch.setattr(carrot_man.time, 'sleep', lambda seconds: clock.__setitem__(0, clock[0] + seconds))
  man = CarrotMan.__new__(CarrotMan)

  def update_navi(*args):
    clock[0] += 30. if len(frames) == 3 else .001
    frames.append(clock[0])
    man.is_running = len(frames) < 100

  man.is_running, man.remote_addr, man.gps_location_service = True, None, ''
  man.save_toggle_values = lambda: None
  man.sm = NS(update=lambda timeout: None, updated={'navRouteNavd': False}, alive={'carrotNavi': False}, valid={'carrotNavi': False, 'carState': False})
  man._select_navigation_route = lambda navi: None
  man.carrot_curve_speed = lambda sm: 0
  man.carrot_navi_route = lambda: ([], [], 300)
  man.carrot_serv = NS(route_curve_kph=0., update_navi=update_navi)
  man.pm = None
  man.get_broadcast_address = lambda: None
  man.get_device_ip = lambda: '192.168.1.54'
  man.ip_address, man.navd_active = '192.168.1.54', True
  man.params_memory = NS(put_nonblocking=lambda key, value: None)
  man.make_send_message = lambda: ''
  man.broadcast_version_info()
  after = [b - a for a, b in zip(frames[5:], frames[6:], strict=False)]
  assert min(after) > .045 and max(after) < .055


EAST, NORTH = 111319.49 * math.cos(math.radians(25.)), 111319.49


def place(east, north):
  return 121.5 + east / EAST, 25. + north / NORTH


class Line:
  """What the loop uses of shapely's LineString."""
  def __init__(self, points):
    self.points, self.length = points, sum(math.dist(a, b) for a, b in zip(points, points[1:], strict=False))

  def interpolate(self, way):
    for a, b in zip(self.points, self.points[1:], strict=False):
      step = math.dist(a, b)
      if way <= step and step:
        break
      way -= step
    k = min(1., way / step) if step else 0.
    return NS(x=a[0] + (b[0] - a[0]) * k, y=a[1] + (b[1] - a[1]) * k)


def on_route(monkeypatch, coordinates, position, v_ego=20.):
  monkeypatch.setattr(carrot_man, '_route_line_type', lambda: Line)
  man = CarrotMan.__new__(CarrotMan)
  man.params, man.sm = NS(get_bool=lambda key: True), {'carState': NS(vEgo=v_ego)}
  man.navi_points, man.navi_points_start_index, man.navi_points_active, man.navd_active, man.route_path = coordinates, 0, True, True, None
  man.carrot_serv = NS(active_carrot=0, vpPosPointLon=position[0], vpPosPointLat=position[1], bearing=0., nRoadLimitSpeed=50, autoNaviSpeedDecelRate=1.2,
                       autoNaviSpeedCtrlEnd=7., last_calculate_gps_time=time.monotonic(), route_curve_kph=0.)
  return man


def test_speed_for_a_bend_of_the_route_fits_into_the_message(monkeypatch):
  """Uploaded Sorento drive: every frame with a bend ahead failed on a numpy number and paused the loop for a second, the NAV icon flashed."""
  bend = [place(80 - 80 * math.cos(a / 10), 100 + 80 * math.sin(a / 10)) for a in range(16)]
  man = on_route(monkeypatch, [place(0, 0), *bend, place(400, 180)], place(0, 5))
  _, _, speed = man.carrot_navi_route()
  assert 20 < speed < 100 and man.carrot_serv.route_curve_kph == speed
  message = messaging.new_message('carrotMan')
  message.carrotMan.routeCurveKph = man.carrot_serv.route_curve_kph


def test_a_long_straight_piece_of_the_route_has_no_way_back(monkeypatch):
  """A piece longer than the 300 m looked at was followed by a point behind it, which looked like a turn on the spot."""
  man = on_route(monkeypatch, [place(0, 0), place(0, 900), place(0, 950)], place(0, 10))
  points, distances, speed = man.carrot_navi_route()
  assert len(points) in (30, 31) and distances[-1] <= 300
  assert all(b[0] > a[0] for a, b in zip(points, points[1:], strict=False)) and speed >= 250


def test_place_on_the_route_is_the_same_as_step_by_step():
  def by_hand(start, route, position):
    best, found = math.inf, -1
    for i in range(start, len(route) - 1):
      (ax, ay), (bx, by) = route[i], route[i + 1]
      dx, dy = bx - ax, by - ay
      t = max(0, min(1, ((position[0] - ax) * dx + (position[1] - ay) * dy) / (dx * dx + dy * dy))) if dx or dy else 0
      distance = haversine(*position, ax + t * dx, ay + t * dy)
      if distance < best:
        best, found = distance, i
      elif distance > best and best < 10:
        break
    return found
  random.seed(3)
  for _ in range(300):
    route, heading = [place(0, 0)], 0.
    x = y = 0.
    for _ in range(60):
      heading += random.gauss(0, .5)
      way = random.choice((0, 5, 20, 80))
      x, y = x + way * math.sin(heading), y + way * math.cos(heading)
      route.append(place(x, y))
    at, start = random.randrange(60), random.randrange(20)
    position = tuple(v + random.gauss(0, 1e-4) for v in route[at])
    assert RoutePath(route).nearest(start, position)[0] == by_hand(start, route, position)


def test_the_way_ahead_ends_with_the_route():
  route = RoutePath([place(0, 0), place(0, 100), place(0, 150)])
  path, index, _ = get_path_after_distance(0, route, place(0, 60), 300)
  assert index == 0 and len(path) == 3 and path[-1] == place(0, 150)
  assert get_path_after_distance(0, RoutePath([]), place(0, 0), 300) == ([], -1, None)


@pytest.mark.parametrize('fails', ['carrot_navi_route', 'update_navi'])
def test_a_failing_frame_does_not_pause_the_loop(monkeypatch, fails):
  clock, frames, reported = [100.], [], []
  monkeypatch.setattr(carrot_man.time, 'monotonic', lambda: clock[0])
  monkeypatch.setattr(carrot_man.time, 'sleep', lambda seconds: clock.__setitem__(0, clock[0] + seconds))
  monkeypatch.setattr(carrot_man, 'queue_carrot_exception_tmux_send', reported.append)
  monkeypatch.setattr(carrot_man.cloudlog, 'exception', lambda text: None)
  man = CarrotMan.__new__(CarrotMan)

  def broken():
    raise TypeError

  def update_navi(*args):
    frames.append(clock[0])
    man.is_running = len(frames) < 60
    if fails == 'update_navi' and len(frames) % 2:
      raise TypeError

  man.is_running, man.remote_addr, man.gps_location_service, man.loop_error_next = True, None, '', 0.
  man.save_toggle_values = lambda: None
  man.sm = NS(update=lambda timeout: None, updated={'navRouteNavd': False}, alive={'carrotNavi': False}, valid={'carrotNavi': False, 'carState': False})
  man._select_navigation_route = lambda navi: None
  man.carrot_curve_speed = lambda sm: 0
  man.carrot_navi_route = broken if fails == 'carrot_navi_route' else lambda: ([], [], 300)
  man.carrot_serv, man.pm = NS(route_curve_kph=0., update_navi=update_navi), None
  man.get_broadcast_address = lambda: None
  man.get_device_ip = lambda: '192.168.1.54'
  man.ip_address, man.navd_active = '192.168.1.54', True
  man.params_memory = NS(put_nonblocking=lambda key, value: None)
  man.make_send_message = lambda: ''
  man.broadcast_version_info()
  assert max(b - a for a, b in zip(frames, frames[1:], strict=False)) < .06 and reported == [
    'broadcast_version_info' if fails == 'update_navi' else fails]
