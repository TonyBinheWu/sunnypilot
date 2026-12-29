"""Camera/UI placement contract without importing device drivers or the GUI."""
import ast
from enum import Enum, StrEnum
from pathlib import Path
import re
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[3]


def load_definition(path, name, scope):
  tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
  definition = next(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == name)
  exec(compile(ast.Module(body=[definition], type_ignores=[]), path, "exec"), scope)
  return scope[name]


def test_camera_irqs_follow_camerad_across_power_save():
  source = (ROOT / "openpilot/system/camerad/main.cc").read_text(encoding="utf-8")
  cores = re.findall(r"util::set_core_affinity\(\{(\d+)\}\)", source)
  assert cores == ["6"]
  camera_core = int(cores[0])
  calls, writes = [], []
  set_power_save = load_definition("openpilot/system/hardware/tici/hardware.py", "set_power_save", {
    "affine_irq": lambda core, action: calls.append((core, action)),
    "sudo_write": lambda value, path: writes.append((value, path)),
  })
  hardware = SimpleNamespace(amplifier=None)
  # Exercise real power-save code, including offline/online transitions, with
  # sysfs writes mocked. Camera work must stay off non-isolated core5.
  for powersave in (False, True, False):
    calls.clear()
    writes.clear()
    set_power_save(hardware, powersave)
    assert calls == [(7, "kgsl-3d0")] + [
      (camera_core, action) for action in
      ("a5", "cci", "cpas_camnoc", "cpas-cdm", "csid", "ife", "csid-lite", "ife-lite")
    ]
    for core in range(4, 8):
      assert ("0" if powersave else "1", f"/sys/devices/system/cpu/cpu{core}/online") in writes


@pytest.mark.parametrize("big_ui", [False, True])
@pytest.mark.parametrize("device_type", ['tici', 'tizi', 'mici'])
def test_ui_updates_onroad_policy_even_without_a_render(big_ui, device_type, monkeypatch):
  calls, events = [], []
  c4 = device_type == 'mici'
  fonts = load_definition("openpilot/system/ui/lib/application.py", "FontWeight", {"BIG_UI": big_ui, "StrEnum": StrEnum})
  init_window = Mock()
  monkeypatch.setitem(sys.modules, "openpilot.selfdrive.ui.device_screen", SimpleNamespace(DeviceScreen=SimpleNamespace))
  states = iter([True, False, True])
  ui_state = SimpleNamespace(started=False)
  ui_state.update = lambda: setattr(ui_state, "started", next(states))
  def scheduler(core, *, enabled, include_little, extra_onroad_cores):
    assert core == 6 and enabled
    assert include_little == (device_type in ('tici', 'tizi'))
    assert extra_onroad_cores == ((7,) if device_type in ('tici', 'tizi') else ())
    return SimpleNamespace(update=lambda onroad, **kw: calls.append(onroad))
  # main() now defers these imports until after the manager forks the UI.
  # Exercise its real import paths without initializing a display or IPC.
  app = SimpleNamespace(init_window=init_window, render=lambda: iter([True, False, True]))
  monkeypatch.setitem(sys.modules, "openpilot.system.ui.lib.application",
                      SimpleNamespace(C4_DISPLAY=c4, OFFSCREEN=True, RECORD=False, FontWeight=fonts, gui_app=app))
  monkeypatch.setitem(sys.modules, "openpilot.selfdrive.ui.ui_state", SimpleNamespace(ui_state=ui_state))
  monkeypatch.setitem(sys.modules, "openpilot.selfdrive.ui.impact_dashcam",
                      SimpleNamespace(ImpactDashcamPrompt=lambda: SimpleNamespace(render=lambda: None)))
  layout_path = "openpilot.selfdrive.ui.layouts.main" if big_ui else "openpilot.selfdrive.ui.mici.layouts.main"
  layout = Mock()
  monkeypatch.setitem(sys.modules, layout_path, SimpleNamespace(**{("MainLayout" if big_ui else "MiciMainLayout"): layout}))
  main = load_definition("openpilot/selfdrive/ui/ui.py", "main", {
    "TICI": True, "BIG_UI": big_ui, "DisplayScheduler": scheduler, "load_driving_view": lambda: None,
    "HARDWARE": SimpleNamespace(get_device_type=lambda: device_type),
    "gc": SimpleNamespace(disable=lambda: events.append("gc_disabled")),
    "set_core_affinity": lambda cores: events.append(tuple(cores)),
    "ensure_ui_sched_other": lambda: events.append("sched_other"),
  })
  main()
  layout.assert_called_once_with()
  expected_weights = tuple(weight for weight in fonts if weight != fonts.PRETENDARD)
  init_window.assert_called_once_with("UI", font_weights=expected_weights, gpu_only_fonts=True)
  assert events == ["gc_disabled", (0,), "sched_other"]
  assert calls == [False, True, False, True]


def test_c4_screen_follows_the_measured_core(monkeypatch):
  applied, seen = [], []
  scheduler = SimpleNamespace(core=6, update=lambda onroad, force=False: applied.append((scheduler.core, onroad, force)))
  model = SimpleNamespace(modelExecutionTime=.042, frameDropPerc=0.)

  class Messages(dict):
    valid = alive = updated = {"modelV2": True}
  cores = iter((6, 7, 7, 6))

  def place(now, onroad, model_time, dropped):
    seen.append((onroad, model_time, dropped))
    return next(cores)
  app = SimpleNamespace(init_window=lambda *a, **k: None, render=lambda: iter([True] * 4), set_display_rate=lambda rate: None,
                        get_active_widget=lambda: None)
  ui_state = SimpleNamespace(started=True, update=lambda: None, sm=Messages(modelV2=model))
  monkeypatch.setitem(sys.modules, "openpilot.system.ui.lib.application",
                      SimpleNamespace(C4_DISPLAY=True, OFFSCREEN=False, RECORD=False, FontWeight=Enum("Fonts", "PRETENDARD NORMAL"), gui_app=app))
  monkeypatch.setitem(sys.modules, "openpilot.selfdrive.ui.ui_state", SimpleNamespace(ui_state=ui_state))
  monkeypatch.setitem(sys.modules, "openpilot.selfdrive.ui.impact_dashcam",
                      SimpleNamespace(ImpactDashcamPrompt=lambda: SimpleNamespace(render=lambda: None)))
  monkeypatch.setitem(sys.modules, "openpilot.selfdrive.ui.device_screen", SimpleNamespace(DeviceScreen=SimpleNamespace))
  monkeypatch.setitem(sys.modules, "openpilot.selfdrive.ui.mici.layouts.main", SimpleNamespace(MiciMainLayout=Mock()))
  main = load_definition("openpilot/selfdrive/ui/ui.py", "main", {
    "TICI": True, "BIG_UI": False, "DisplayScheduler": lambda *a, **k: scheduler, "load_driving_view": lambda: None,
    "HARDWARE": SimpleNamespace(get_device_type=lambda: "mici"), "gc": SimpleNamespace(disable=lambda: None),
    "set_core_affinity": lambda cores: None, "ensure_ui_sched_other": lambda: None, "time": time, "cloudlog": SimpleNamespace(event=None),
    "C4DisplayRate": lambda: SimpleNamespace(target=lambda *a: 60), "C4UiPlacement": lambda log: SimpleNamespace(update=place),
  })
  main()
  # A move is applied at once, the rest keeps the half-second check.
  assert applied == [(6, False, True), (6, True, False), (7, True, True), (7, True, False), (6, True, True)]
  assert seen == [(True, .042, False)] * 4


def test_camera_isolated_from_card_and_planner_without_priority_changes():
  # Separate card/radard and planner/radarcan; share camera with short controls.
  placements = {
    "openpilot/selfdrive/car/card.py": (5, "Priority.CTRL_HIGH"),
    "openpilot/selfdrive/controls/controlsd.py": (6, "Priority.CTRL_HIGH"),
    "openpilot/selfdrive/selfdrived/selfdrived.py": (6, "Priority.CTRL_HIGH"),
    "openpilot/selfdrive/controls/plannerd.py": (4, "Priority.CTRL_LOW"),
    "openpilot/selfdrive/carrot/radar/radarcan.py": (4, "Priority.CTRL_LOW"),
    "openpilot/selfdrive/carrot/radar/radard_dpath.py": (5, "Priority.CTRL_LOW"),
    "openpilot/selfdrive/modeld/modeld.py": (7, "54"),
  }
  for path, (core, priority) in placements.items():
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and
             isinstance(n.func, ast.Name) and n.func.id == "config_realtime_process"]
    assert len(calls) == 1, path
    assert ast.literal_eval(calls[0].args[0]) == core, path
    assert ast.unparse(calls[0].args[1]) == priority, path
