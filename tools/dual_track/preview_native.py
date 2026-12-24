"""Render the native UI layers against isolated, synthetic data on a desktop."""
import argparse
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import time
from unittest.mock import patch

import pyray as rl

from openpilot.cereal import log
from openpilot.selfdrive.ui.home_surface import HomeStatus
from openpilot.selfdrive.ui.layout_profile import defaults
from openpilot.selfdrive.ui.onroad.reality_scene import RealityScene, draw_scene_instruments
from openpilot.selfdrive.ui.widgets.device_home import DeviceHome
from openpilot.system.ui import spinner
from openpilot.system.ui.lib.application import FontWeight, gui_app
from openpilot.system.ui.lib.multilang import multilang, tr


class Samples(dict):
  def __init__(self, stamp):
    super().__init__()
    self.stamp = stamp
    self.valid, self.seen, self.logMonoTime, self.recv_frame = {}, {}, {}, {}

  def add(self, name, **fields):
    obj = log.Event.new_message().init(name)
    for key, value in fields.items():
      setattr(obj, key, value)
    self[name] = obj
    self.valid[name] = self.seen[name] = True
    self.logMonoTime[name], self.recv_frame[name] = self.stamp, 10
    return obj


def driving(rect, compact, *, change=None, light=99., span=None, rear=None, travel=0., **shown):
  """change(sm) edits the samples, light is that of the camera (0 dark, 100 bright), span a tunnel in m ahead."""
  from openpilot.selfdrive.ui.device_design import DrivingViewSelector
  # The road and HUD renderers see a single frozen frame. Never contact a
  # camera, a map publisher, the perception filesystem or a real car.
  now = time.monotonic()
  stamp = round(now * 1e9)
  sm = Samples(stamp)
  sm.add("carState", canValid=True, gearShifter="drive", vEgo=18., vEgoCluster=18., vCruise=80.)
  sm.add("carControl", latActive=True, longActive=True)
  sm.add("selfdriveState", enabled=True, personality="standard")
  sm.add("driverMonitoringState", activePolicy="vision", visionPolicyState=dict(faceDetected=True))
  sm.add("driverStateV2", frameId=10, leftDriverData=dict(leftEyeProb=.96, rightEyeProb=.96))
  sm.add("carrotMan", vehicleNaviAvailable=True)
  sm.alive = sm.seen.copy()
  sm.add("longitudinalPlan", plannerProfile="sunny", speedConstraint="cruise", myDrivingMode=3, aTarget=0.)
  sm.add("navInstructionCarrot", carrotSource="native", carrotSourceMonoTime=stamp,
         speedLimit=80./3.6, maneuverType="turn", maneuverModifier="right", maneuverDistance=380., distanceRemaining=850.)
  z = list(range(2, 67, 2))
  def line(y):
    return dict(x=z, y=[y+.0017*d*d for d in z], z=[0.]*len(z))
  sm.add("modelV2", laneLines=[line(x) for x in (-5.25, -1.75, 1.75, 5.25)],
         roadEdges=[line(-5.6), line(5.6)], roadEdgeStds=[.1, .1], position=line(0),
         laneLineProbs=[.8, .95, .95, .9], timestampEof=stamp,
         meta={"disengagePredictions": {"brakeDisengageProbs": [.08], "steerOverrideProbs": [.06]}})
  if change is not None:
    change(sm)
  state = NS(sm=sm, started=True, started_frame=1, is_metric=True, always_on_dm=True, CP=NS(carFingerprint="KIA_EV6"), light_sensor=light)
  style = defaults()["devices"]["c4" if compact else "c3x"]
  view = RealityScene(style, font=gui_app.font(FontWeight.DISPLAY), translate=tr, compact_chase=compact)
  view.next_style_check = view.next_objects = float("inf")
  view.inset_map = view.show_world = False
  view.objects = (("motorcycle", 12., -3., None), ("car", 19., .6, None))
  view.scene_exposure = now
  if rear is not None:
    view.corner_vehicles = NS(positions=lambda *_: rear)
    view.corner_frame = "sample"
    if any(z >= -view.framing.RANGE for z, _ in rear):
      view.framing.distance = view.framing.BACK
      view.framing.update = lambda *_: view.framing.BACK
  from openpilot.selfdrive.ui.driving_intent import displayed_gap
  from openpilot.selfdrive.ui.onroad import driver_preview, scene_hud
  from openpilot.selfdrive.ui.onroad.scene_instruments import graphics_card
  with patch("openpilot.selfdrive.ui.onroad.reality_scene.time.monotonic", return_value=now):
    view.light.update(1, now, light, 0.)
    if span is not None:
      view.light.start, view.light.end = span
      view.light.sure, view.light.inside = True, span[0] <= 0
      view.light._tunnel = lambda *_: None
    view.light.value = 1. if view.light.dark or span is not None and span[0] <= 0 else 0.
    view.light.travel = travel
    view.backdrop = rect
    view.draw(rl.Rectangle(rect.x + rect.width*.09, rect.y, rect.width, rect.height), state)
    hud = scene_hud.SceneHud(compact)
    draw_scene_instruments(rect, state, hud, scene=view, gear="D", gap=displayed_gap(sm, now, 1), engaged=sm["selfdriveState"].enabled, **shown)
    s = scene_hud.scale(rect)
    graphics_card(rect, True, compact=compact, right=rect.x + rect.width - (18 if compact else 246))
    if shown.get("picking"):
      selector = DrivingViewSelector(compact)
      selector.draw(rect, 0, True, scene_hud.selector_area(rect, s))
    amber = scene_hud.color(scene_hud.AMBER)
    scene_hud.blind_spots(rect, s, amber if sm["carState"].leftBlindspot else None, amber if sm["carState"].rightBlindspot else None)
    with patch.object(driver_preview, "ui_state", state):
      dm = driver_preview.DriverPreview(compact)
      dm.theme = scene_hud.theme(view.light.night)
      dm.draw_onroad(rect, False)


def settings(rect, small):
  if small:
    from openpilot.selfdrive.ui.mici.layouts.settings.menu import SettingsGrid
    from openpilot.selfdrive.ui.mici.layouts.settings.navigation import HEADER_HEIGHT, SettingsToolbar
    entries = {"display": ("Display & units", None), "network": ("Network", None), "egpu": ("Models & eGPU", None)}
    grid = SettingsGrid(entries, list(entries) + [None]*8)
    bar = SettingsToolbar(grid.title, None, lambda: None, lambda: None, grid.can_page)
    grid._render(rl.Rectangle(8, HEADER_HEIGHT+8, rect.width-16, rect.height-HEADER_HEIGHT-16))
    bar._render(rl.Rectangle(0, 0, rect.width, HEADER_HEIGHT))
  else:
    from openpilot.selfdrive.ui.device_design import BAR, MINT, DisplaySettings, caption
    # Instantiate the display panel alone. The main settings constructor would start Wi-Fi management.
    rl.draw_rectangle_rec(rl.Rectangle(0, 0, rect.width, 140), BAR)
    caption(rl.Rectangle(45, 0, 600, 140), "FormosaPilot", 48, MINT)
    caption(rl.Rectangle(650, 0, 1200, 140), tr("Display & units"), 52)
    panel = DisplaySettings(None)
    panel.values = {"IsMetric": True, "DrivingSceneView": 0, "DeviceSceneEco": False, "DeviceSceneDim": False}
    panel._render(rl.Rectangle(45, 158, rect.width-90, rect.height-200))


def power(rect, small):
  if small:
    from openpilot.selfdrive.ui.mici.widgets.dialog import BigConfirmationDialog
    icon = gui_app.texture("icons_mici/settings/device/power.png", 64, 66)
    dialog = BigConfirmationDialog(tr("slide to\n{action}").format(action=tr("power off")), icon, lambda: None,
                                   exit_on_confirm=False, red=True)
  else:
    from openpilot.system.ui.widgets.confirm_dialog import ConfirmDialog
    dialog = ConfirmDialog(tr("Are you sure you want to power off?"), tr("Power Off"), power=True)
  dialog._render(rect)


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("device", choices=["c4", "c3x"])
  parser.add_argument("output", type=Path)
  args = parser.parse_args()
  if Path("/AGNOS").exists() or Path("/TICI").exists():
    raise SystemExit("Preview is for desktop use only")
  isolated = NS(device=NS(awake=False), ui_state=NS(), UIStatus=NS())
  sys.modules["openpilot.selfdrive.ui.ui_state"] = isolated
  args.output.mkdir(parents=True, exist_ok=True)
  small = args.device == "c4"
  w, h = (536, 240) if small else (2160, 1080)
  rect = rl.Rectangle(0, 0, w, h)
  gui_app._width, gui_app._height, gui_app._scale = w, h, 1
  multilang._language = "zh-CHT"
  multilang.setup()
  rl.set_config_flags(rl.ConfigFlags.FLAG_WINDOW_HIDDEN)
  rl.set_trace_log_level(rl.TraceLogLevel.LOG_WARNING)
  rl.init_window(w, h, "FormosaPilot")
  gui_app._load_fonts((FontWeight.NORMAL, FontWeight.MEDIUM, FontWeight.BOLD, FontWeight.SEMI_BOLD,
                       FontWeight.PRETENDARD, FontWeight.DISPLAY))
  gui_app._patch_text_functions()
  target = rl.load_render_texture(w, h)

  def frame(name, paint):
    rl.begin_texture_mode(target)
    rl.clear_background((8, 20, 33, 255))
    paint()
    rl.end_texture_mode()
    path = args.output / f"{args.device}-{name}.png"
    pixels = rl.load_image_from_texture(target.texture)
    rl.image_flip_vertical(pixels)
    if not rl.export_image(pixels, path.as_posix()):
      raise RuntimeError(path)
    rl.unload_image(pixels)
    print(path)

  with patch.object(spinner, "start_ip_monitor"), patch.object(spinner, "label_with_port", return_value="192.0.2.1:6999"):
    startup = spinner.Spinner()
    startup.status.update("Building software")
    startup.status.update("64")
    frame("boot", lambda: startup.render(w, h, .72))
    startup.close()
  home = DeviceHome(small)
  if not small:
    from openpilot.selfdrive.ui.layouts.sidebar import Sidebar, SIDEBAR_WIDTH
    sidebar = Sidebar()
    sidebar._net_type = "Wi-Fi"
    sidebar._net_strength = 3

  def garage():
    left = 0 if small else SIDEBAR_WIDTH
    if not small:
      sidebar._render(rl.Rectangle(0, 0, left, h))
    home.draw(rl.Rectangle(left, 0, w-left, h), status, "sample · 0123456", "192.0.2.1")

  for car, day in (("EV6", False), ("EV9", True), ("Sorento", False)):
    status = HomeStatus("09:41" if day else "20:16", day, car, "standby", "48°C", "42°C", "68%", "Wi-Fi")
    frame(car, garage)
  frame("drive", lambda: driving(rect, small))
  frame("drive-night", lambda: driving(rect, small, light=20.))
  frame("drive-tunnel", lambda: driving(rect, small, light=20., span=(-40., 90.), travel=5.))
  frame("drive-entrance", lambda: driving(rect, small, span=(45., 400.)))
  frame("drive-follower", lambda: driving(rect, small, light=20., rear=((-7.5, .3),)))
  frame("drive-behind", lambda: driving(rect, small, rear=((-24., 0.), (-45., -3.4))))
  frame("settings", lambda: settings(rect, small))
  frame("power", lambda: power(rect, small))
  rl.unload_render_texture(target)
  rl.close_window()


if __name__ == "__main__":
  main()
