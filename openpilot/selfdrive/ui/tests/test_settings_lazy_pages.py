from types import SimpleNamespace
from unittest.mock import Mock

from openpilot.selfdrive.ui.mici.layouts.settings import menu
from openpilot.system.ui.widgets.scroller import NavScroller


def test_c3x_opens_panel_once_and_preserves_show_hide_order():
  from openpilot.selfdrive.ui.layouts.settings.settings import PanelInfo, PanelType, SettingsLayout

  events = []
  def panel(name):
    return SimpleNamespace(show_event=lambda: events.append((name, "show")), hide_event=lambda: events.append((name, "hide")))

  models = panel("models")
  make_models = Mock(return_value=models)
  layout = SimpleNamespace(_current_panel=PanelType.DEVICE, _extra=[], _panels={
    PanelType.DEVICE: PanelInfo("device", panel("device")),
    PanelType.EGPU: PanelInfo("models", make_models),
  })
  SettingsLayout.set_current_panel(layout, PanelType.DEVICE)
  make_models.assert_not_called()
  for key in (PanelType.EGPU, PanelType.EGPU, PanelType.DEVICE, PanelType.EGPU):
    SettingsLayout.set_current_panel(layout, key)
  make_models.assert_called_once_with()
  assert layout._panels[PanelType.EGPU].instance is models
  assert events == [("device", "hide"), ("models", "show"), ("models", "hide"), ("device", "show"),
                    ("device", "hide"), ("models", "show")]


def test_c4_model_page_reuses_same_header_and_page(monkeypatch):
  model_page = NavScroller()
  build_models = Mock(return_value=model_page)
  grid = menu.SettingsGrid({"models": ("Models", build_models), "other": ("Other", object())}, ["models", "other"])
  push = Mock()
  monkeypatch.setattr(menu.gui_app, "push_widget", push)
  grid.activate("other")
  build_models.assert_not_called()
  grid.activate("models")
  header = model_page._header
  assert header is not None
  grid.activate("other")
  grid.activate("models")
  assert model_page._header is header
  build_models.assert_called_once_with()
  assert [c.args[0] for c in push.call_args_list] == [grid.pages["other"][1], model_page, grid.pages["other"][1], model_page]


def test_firehose_updates_only_when_visible_awake_offroad_and_previous_fetch_finished(monkeypatch):
  from openpilot.selfdrive.ui.mici.layouts.settings import firehose

  page = object.__new__(firehose.FirehoseLayoutBase)
  page._next_stats_update = 0.
  page._update_thread = None
  running = Mock()
  running.is_alive.return_value = True
  start_worker = Mock(return_value=running)
  clock = Mock(return_value=0.)
  state = SimpleNamespace(started=False)
  display = SimpleNamespace(awake=True)
  monkeypatch.setattr(firehose, "threading", SimpleNamespace(Thread=start_worker))
  monkeypatch.setattr(firehose, "time", SimpleNamespace(monotonic=clock))
  monkeypatch.setattr(firehose, "ui_state", state)
  monkeypatch.setattr(firehose, "device", display)

  for visible, awake, started in ((False, True, False), (True, False, False), (True, True, True)):
    page.set_visible(visible)
    display.awake, state.started = awake, started
    page._update_state()
  start_worker.assert_not_called()
  state.started = False
  page._update_state()
  start_worker.assert_called_once_with(target=page._fetch_firehose_stats, name="firehose-stats", daemon=True)
  running.start.assert_called_once_with()
  clock.return_value = 40.
  page._update_state()
  assert running.start.call_count == 1
  running.is_alive.return_value = False
  page._update_state()
  assert running.start.call_count == 2
  clock.return_value = 69.
  page._update_state()
  assert running.start.call_count == 2
