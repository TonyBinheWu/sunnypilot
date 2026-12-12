from itertools import combinations
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
import pyray as rl

from openpilot.cereal import log
from openpilot.selfdrive.ui.driving_intent import displayed_gap
from openpilot.selfdrive.ui.home_surface import home_scene, home_status, UNKNOWN
from openpilot.selfdrive.ui.mici.layouts import home
from openpilot.selfdrive.ui.widgets.garage import profile


class Messages(dict):
  def __init__(self):
    super().__init__()
    self.valid, self.logMonoTime, self.seen, self.recv_frame = {}, {}, {}, {}
    for service in ("deviceState", "selfdriveState", "modelV2"):
      self[service] = log.Event.new_message().init(service)
      self.valid[service] = self.seen[service] = True
      self.recv_frame[service] = 10
      self.logMonoTime[service] = 100_000_000_000


@pytest.fixture
def state():
  sm = Messages()
  sm["deviceState"].cpuTempC = [44., float("nan"), 51.]
  sm["deviceState"].gpuTempC = [46.]
  sm["deviceState"].networkType = "wifi"
  sm["deviceState"].freeSpacePercent = 39.
  return NS(CP=NS(carFingerprint="KIA_EV6_PE"), started=False, sm=sm)


@pytest.mark.parametrize(("compact", "size"), [(True, (536, 240)), (False, (465, 270))])
def test_actions_do_not_overlap(compact, size):
  w, h, _, _, _, actions = home_scene(compact)
  assert (w, h) == size
  assert set(actions) == {"pair", "settings", "web", "remote", "driving", "mode" if compact else "more"}
  for x, y, width, height in actions.values():
    assert x >= 0 and width >= 80 and y >= 0 and height >= 48 and x+width <= w and y+height <= h
  for (x, y, w1, h1), (u, v, w2, h2) in combinations(actions.values(), 2):
    assert x+w1 <= u or u+w2 <= x or y+h1 <= v or v+h2 <= y


@pytest.mark.parametrize(("code", "name"), [
  ("KIA_EV6", "EV6"), ("KIA_EV6_PE", "EV6"), ("KIA_EV9", "EV9"),
  ("KIA_SORENTO_2024", "Sorento"), ("KIA_SORENTO_HEV_4TH_GEN", "Sorento"), ("EV9_UNKNOWN", "")])
def test_exact_vehicle_profile_and_bounded_geometry(state, code, name):
  state.CP.carFingerprint = code
  assert home_status(state, 100., 0).vehicle == name
  if name:
    assert profile(0, 0, 1, name) is profile(0, 0, 1, name)
    assert profile.cache_info().currsize == 1


def test_taipei_clock_stale_unset_and_invalid_sensors(state):
  # Epoch day boundary at UTC midnight.
  day = 1_735_689_600
  s = home_status(state, 100., day)
  assert (s.clock, s.day, s.cpu, s.gpu, s.network, s.space) == ("08:00", True, "51°C", "46°C", "Wi-Fi", "39%")
  assert not home_status(state, 100., day+36000).day
  assert home_status(state, 100., 0).clock == "--:--"
  for now in (99.99, 102.5):
    s = home_status(state, now, day)
    assert s.cpu == s.gpu == s.network == s.space == UNKNOWN
  device = state.sm["deviceState"]
  device.cpuTempC, device.gpuTempC, device.freeSpacePercent = [], [-1., 0.], float("inf")
  s = home_status(state, 100., day)
  assert s.cpu == s.gpu == s.space == UNKNOWN
  state.sm.valid["deviceState"] = False
  assert home_status(state, 100., day).network == UNKNOWN


def test_usb_presence_never_means_running(state):
  state.usbgpu_present = True
  state.sm["modelV2"].actionModelSource = "usbGpu"
  assert home_status(state, 100., 0).model == "standby"
  state.started = True
  assert home_status(state, 100., 0).model == "usbGpu"
  assert home_status(state, 100.15, 0).model == ""
  state.sm["modelV2"].actionModelSource = "internal"
  assert home_status(state, 100., 0).model == "internal"


@pytest.mark.parametrize("value", range(4))
def test_gap_follows_published_setting_and_session(state, value):
  state.sm["selfdriveState"].personality = value
  assert displayed_gap(state.sm, 100., 10) == str(value+1)
  assert displayed_gap(state.sm, 100., 11) == UNKNOWN
  assert displayed_gap(state.sm, 100.51, 10) == UNKNOWN
  state.sm.valid["selfdriveState"] = False
  assert displayed_gap(state.sm, 100., 10) == UNKNOWN


def test_swipe_across_car_or_onroad_transition_cannot_launch_settings(monkeypatch):
  offroad = Mock(return_value=True)
  monkeypatch.setattr(home, "ui_state", NS(is_offroad=offroad))
  page = object.__new__(home.MiciHomeLayout)
  page.home = NS(hit=lambda _: "driving", pressed=None)
  page._did_long_press = False
  page._on_driving = Mock()
  for release, parked in ((205, True), (104, False), (102, True)):
    offroad.return_value = True
    page._handle_mouse_press(rl.Vector2(100, 100))
    offroad.return_value = parked
    page._handle_mouse_event(NS(pos=rl.Vector2(release, 100)))
    page._handle_mouse_release(rl.Vector2(release, 100))
    assert page._on_driving.call_count == int(parked and release == 102)


def test_mode_drag_cancels_hold_even_after_return():
  page = object.__new__(home.MiciHomeLayout)
  page.home = NS(hit=lambda _: "mode", pressed=None)
  page._handle_mouse_press(rl.Vector2(449, 211))
  page._mouse_down_t = 101.
  for x in (480, 450):
    page._handle_mouse_event(NS(pos=rl.Vector2(x, 211)))
  assert page.home.pressed is None and page._mouse_down_t is None


@pytest.mark.parametrize("width", [238, 476])
def test_compact_hud_clearances_in_both_road_panes(width, monkeypatch):
  from openpilot.selfdrive.ui import device_design as design
  from openpilot.selfdrive.ui.dm_preview import preview_rect

  rect = rl.Rectangle(536, 8, width, 240)
  dm = rl.Rectangle(*preview_rect(rect.x, rect.y, 536, 240, True))
  rear = rl.Rectangle(rect.x+width*.30, rect.y+213, width*.27, 26)
  vision = rl.Rectangle(rect.x+width-94, rect.y+56, 84, 78)
  cues, status, selector = design.compact_stack(rect)
  for area in (cues, status, selector):
    assert rect.x <= area.x and area.x+area.width <= rect.x+width
    assert area.y >= rect.y+75 and area.y+area.height <= rect.y+240
    assert not rl.check_collision_recs(area, dm)
    assert not rl.check_collision_recs(area, rear)
    if width == 476:
      assert not rl.check_collision_recs(area, vision)
  for a, b in combinations((cues, status, selector), 2):
    assert not rl.check_collision_recs(a, b)
  assert selector.width >= 90 and selector.height >= 42
  monkeypatch.setattr(design, "tile", Mock())
  picker = design.DrivingViewSelector(True)
  picker.draw(rect, 0, True)
  assert not picker.begin(rl.Vector2(dm.x+42, dm.y+55))
  assert picker.begin(rl.Vector2(selector.x+45, selector.y+21))


@pytest.mark.parametrize("valid,timeout,stamp,start,expected", [
  (True, False, 100., 1, "D"), (False, False, 100., 1, UNKNOWN), (True, True, 100., 1, UNKNOWN),
  (True, False, 99., 1, UNKNOWN), (True, False, 101., 1, UNKNOWN), (True, False, 100., 11, UNKNOWN)])
def test_gear_requires_current_can_state(monkeypatch, state, valid, timeout, stamp, start, expected):
  from openpilot.selfdrive.ui.mici.onroad import hud_renderer

  state.started_frame = start
  sm = state.sm
  sm["carState"] = NS(canValid=valid, canTimeout=timeout, gearShifter="drive", gearStep=0)
  sm.seen["carState"] = sm.valid["carState"] = True
  sm.recv_frame["carState"], sm.logMonoTime["carState"] = 10, round(stamp*1e9)
  monkeypatch.setattr(hud_renderer, "ui_state", state)
  assert hud_renderer.HudRenderer._get_gear_text(None, 100.) == expected


@pytest.mark.parametrize("count", [1, 2, 3])
@pytest.mark.parametrize("offset", [-185, 0, 164])
@pytest.mark.parametrize("panel_x", [4, 10, 54])
def test_c4_camera_values_fit_before_status_at_layout_extremes(monkeypatch, count, offset, panel_x):
  from openpilot.selfdrive.ui.device_design import compact_stack
  from openpilot.selfdrive.ui.mici.onroad import hud_renderer as hud

  def measure(font, text, size):
    return NS(x=len(text)*size*.76, y=size*1.16)

  monkeypatch.setattr(hud, "measure_text_cached", measure)
  x = compact_stack(rl.Rectangle(0, 0, 476, 240))[1].x
  speed, cruise = "8"*count, "110"
  fs, left, _ = hud.speed_label(None, speed, 88, panel_x+12, x-79, panel_x+18+offset)
  fc, middle, _ = hud.speed_label(None, cruise, 48, x-70, x-6, panel_x+233+offset, centered=True)
  assert fs >= 50 and fc >= 24
  assert left >= panel_x+12
  assert left + measure(None, speed, fs).x + 8 <= middle
  assert middle + measure(None, cruise, fc).x + 5 <= x
