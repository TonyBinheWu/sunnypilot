#!/usr/bin/env python3
import gc
import importlib
import time

from openpilot.system.hardware import HARDWARE, TICI
from openpilot.common.realtime import set_core_affinity
from openpilot.common.swaglog import cloudlog
from openpilot.common.display_scheduling import C4UiPlacement, DisplayScheduler
from openpilot.selfdrive.ui.carrot_ui_sched import C4DisplayRate, ensure_ui_sched_other
from openpilot.system.ui.lib.display_layout import uses_big_layout

BIG_UI = uses_big_layout()

# Loaded on first use elsewhere. An update replaces the files of a running UI, and new ones do not fit the modules already in memory.
DRIVING_VIEW = ("onroad.reality_scene", "onroad.scene_objects", "onroad.scene_occupancy", "onroad.scene_yolo_preview", "onroad.scene_depth",
                "onroad.scene_instruments", "onroad.scene_hud", "signal_status", "stop_object", "device_design", "lane_change_notice")


def load_driving_view():
  for name in DRIVING_VIEW:
    try:
      importlib.import_module(f"openpilot.selfdrive.ui.{name}")
    except Exception:
      cloudlog.exception(f"driving view: {name} not loaded")


def main():
  # C3/C3X can use core7 as well as little cores and core6.
  # C4 retains core6; all onroad UI workers remain SCHED_OTHER/nice19.
  c3 = TICI and HARDWARE.get_device_type() in ('tici', 'tizi')
  scheduler = DisplayScheduler(6, enabled=TICI, include_little=c3, extra_onroad_cores=(7,) if c3 else ())
  # GC는 계속 끈다 — 기존 config_realtime_process가 하던 GC pause(프레임
  # 히치) 방지는 유지해야 한다.
  gc.disable()
  # Offroad power-save offlines cores4..7; bootstrap on always-online core0.
  set_core_affinity([0])
  # SCHED_OTHER 계약 명시 적용 + readback 검증 (실패는 fail-stop)
  ensure_ui_sched_other()
  scheduler.update(False, force=True)

  # The manager preimports process entry points before forking. Create the UI's
  # message subscriptions and load the selected widget tree in the UI process.
  from openpilot.system.ui.lib.application import C4_DISPLAY, OFFSCREEN, RECORD, FontWeight, gui_app
  from openpilot.selfdrive.ui.ui_state import ui_state
  from openpilot.selfdrive.ui.impact_dashcam import ImpactDashcamPrompt
  from openpilot.selfdrive.ui.device_screen import DeviceScreen
  if BIG_UI:
    from openpilot.selfdrive.ui.layouts.main import MainLayout
  else:
    from openpilot.selfdrive.ui.mici.layouts.main import MiciMainLayout as MainLayout
  load_driving_view()
  # The update spinner runs separately and owns its Pretendard atlas.
  device_fonts = c3 or C4_DISPLAY
  font_weights = tuple(weight for weight in FontWeight if weight != FontWeight.PRETENDARD) if device_fonts else None
  gui_app.init_window("UI", font_weights=font_weights, gpu_only_fonts=device_fonts)
  gui_app.remote_screen = DeviceScreen()
  layout = MainLayout()
  gui_app.remote_screen.driving_visible = lambda: (ui_state.started and gui_app.get_active_widget() is layout and
                                                  layout.driving_view_visible())
  impact_prompt = ImpactDashcamPrompt()
  display_rate = C4DisplayRate() if C4_DISPLAY and not OFFSCREEN and not RECORD else None
  placement = C4UiPlacement(log=cloudlog.event) if display_rate is not None and TICI else None

  for rendered in gui_app.render():
    ui_state.update()
    if placement is not None:
      sm = ui_state.sm
      model_alive = sm.valid["modelV2"] and sm.alive["modelV2"]
      core = placement.update(time.monotonic(), ui_state.started,
                              sm["modelV2"].modelExecutionTime if model_alive and sm.updated["modelV2"] else None,
                              not model_alive or sm["modelV2"].frameDropPerc >= 1)
      moved, scheduler.core = core != scheduler.core, core
      scheduler.update(ui_state.started, force=moved)
    else:
      scheduler.update(ui_state.started)
    if display_rate is not None:
      gui_app.set_display_rate(display_rate.target(ui_state.started, ui_state.sm, time.monotonic()))
    if rendered:
      impact_prompt.render()


if __name__ == "__main__":
  main()
