import socket
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.carrot import carrot_man
from openpilot.selfdrive.carrot.carrot_man import CarrotMan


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
