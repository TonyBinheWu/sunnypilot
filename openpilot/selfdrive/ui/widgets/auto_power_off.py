"""Native choice of how long the device stays on after the car is turned off."""
import time

from openpilot.system.ui.lib.multilang import tr

PARAM = "MaxTimeOffroadMin"
DEFAULT = 60
PRESETS = (0, 5, 10, 30, 60, 180, 600, 1440)  # minutes, 0 is right after the car is off
TITLE = "Auto power off"
DESCRIPTION = "How long the device stays on after the car is turned off. Updates and uploads need this time. A low car battery turns it off earlier."


def label(minutes):
  if minutes <= 0:
    return tr("When car is off")
  if minutes % 60 == 0:
    return tr("{} h").format(minutes // 60)
  return tr("{} min").format(minutes)


class PowerOffTime:
  def __init__(self, params):
    self.params = params
    self.next_read = 0.
    self.minutes = DEFAULT

  def current(self):
    if time.monotonic() >= self.next_read:
      self.next_read = time.monotonic() + 1
      saved = self.params.get(PARAM, return_default=True)
      self.minutes = DEFAULT if saved is None else max(0, saved)
    return self.minutes

  def choices(self):
    # The web page can save other values. Keep showing the saved one.
    return sorted({*PRESETS, self.current()})

  def save(self, minutes):
    self.params.put(PARAM, minutes)
    self.minutes = minutes


def auto_power_off_item(params):
  from openpilot.system.ui.lib.application import gui_app
  from openpilot.system.ui.widgets import DialogResult
  from openpilot.system.ui.widgets.list_view import button_item
  from openpilot.system.ui.widgets.option_dialog import MultiOptionDialog
  setting = PowerOffTime(params)

  def choose():
    options = {label(m): m for m in setting.choices()}

    def done(result):
      if result == DialogResult.CONFIRM and dialog.selection in options:
        setting.save(options[dialog.selection])

    dialog = MultiOptionDialog(tr(TITLE), list(options), label(setting.current()), callback=done)
    gui_app.push_widget(dialog)

  item = button_item(lambda: tr(TITLE), lambda: tr("SELECT"), lambda: tr(DESCRIPTION), callback=choose)
  item.action_item.set_value(lambda: label(setting.current()))
  return item


def auto_power_off_page(params):
  import pyray as rl
  from openpilot.selfdrive.ui.device_design import BASE, grid_cells, tile
  from openpilot.selfdrive.ui.mici.layouts.settings.navigation import DeviceTouchMenu, SettingsDetail
  from openpilot.system.ui.widgets.nav_widget import NavWidget
  setting = PowerOffTime(params)

  class Choices(DeviceTouchMenu):
    background = BASE

    def activate(self, key):
      setting.save(key)

    def _render(self, rect):
      choices = setting.choices()
      self.targets = dict(zip(choices, grid_cells(rect, len(choices), (len(choices) + 1) // 2, 8), strict=True))
      for minutes, box in self.targets.items():
        tile(box, label(minutes), 25, minutes in (setting.current(), self._pressed_target))

  class PowerOffPage(SettingsDetail, NavWidget):
    def __init__(self):
      super().__init__()
      self.init_settings_header(TITLE)
      self.choices = self._child(Choices())
      self.choices.set_enabled(lambda: self.enabled and not self.is_dismissing)

    def _render_body(self, rect):
      self.choices.render(rl.Rectangle(rect.x + 8, rect.y + 7, rect.width - 16, rect.height - 15))

  return PowerOffPage()


def auto_power_off_big_button(params):
  from openpilot.selfdrive.ui.mici.widgets.button import BigButton
  from openpilot.system.ui.lib.application import gui_app
  setting = PowerOffTime(params)

  class PowerOffButton(BigButton):
    def _update_state(self):
      super()._update_state()
      text = label(setting.current())
      if text != self.get_value():
        self.set_value(text)

  button = PowerOffButton(tr("auto power off"), label(setting.current()), gui_app.texture("icons_mici/settings/device/power.png", 64, 66))

  button.set_click_callback(lambda: gui_app.push_widget(auto_power_off_page(params)))
  return button
