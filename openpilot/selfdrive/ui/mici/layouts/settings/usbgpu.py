from openpilot.selfdrive.ui.lib.model_choices import ModelChoices
from openpilot.selfdrive.ui.lib.hardware_status import localize_hardware_status
from openpilot.system.ui.lib.multilang import tr
import threading
import time
from pathlib import Path

import pyray as rl

from openpilot.common import device_inference as policy
from openpilot.common.file_chunker import get_manifest_path
from openpilot.selfdrive.modeld.helpers import active_usbgpu_compiled_path
from openpilot.selfdrive.ui.mici.widgets.button import BigButton
from openpilot.selfdrive.ui.mici.widgets.dialog import BigConfirmationDialog, BigInputDialog, BigDialog
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.hardware.usbgpu import check_usbgpu, get_usbgpu_device, usbgpu_status
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.widgets import Widget
from openpilot.selfdrive.ui.mici.layouts.settings.navigation import info_fields
from openpilot.system.ui.widgets.scroller import NavScroller


class UsbGpuInfoLayout(Widget):
  def __init__(self):
    super().__init__()
    self._next_status = 0.
    self.set_rect(rl.Rectangle(0, 0, 360, 180))
    self._status_value = self._link_value = ""

  def _update_state(self):
    now = time.monotonic()
    if now < self._next_status:
      return
    self._next_status = now + 1.
    status = usbgpu_status(ui_state.usbgpu_compiled, ui_state.usbgpu_loading, ui_state.usbgpu_active,
                          ui_state.usbgpu_startup_failed, compile_pending=ui_state.usbgpu_compile_pending)
    self._status_value = tr("lat2v unavailable") if status == "startup failed" and ui_state.lat2v_no_plan else localize_hardware_status(status)
    recovery = getattr(ui_state, 'usbgpu_recovery_badge', None)
    if recovery and not ui_state.usbgpu_active:
      self._status_value = recovery[0]
    device = get_usbgpu_device()
    if device is not None and policy.C4:
      from openpilot.selfdrive.modeld.egpu_power_guard import TRIP
      if TRIP.exists():
        self._status_value = tr("Power protection active")
      elif not policy.direct_rating() and status not in ("firmware mismatch", "multiple devices"):
        self._status_value = tr("Confirm socket rating")
    if device is None:
      value = tr("not connected")
    elif device.speed_mbps >= 1000 and device.speed_mbps % 1000 == 0:
      value = f"{device.speed_mbps // 1000} Gbps"
    else:
      value = f"{device.speed_mbps} Mbps"
    self._link_value = value

  def _render(self, rect):
    info_fields(rect, ((tr("status"), self._status_value), (tr("USB link"), self._link_value)))


class CheckUsbGpuButton(BigButton):
  def __init__(self):
    super().__init__(tr("check connection"), "", gui_app.texture("icons_mici/settings/network/wifi_strength_full.png", 76, 56))
    self._running = False
    self._result: str | None = None

  def _handle_mouse_release(self, mouse_pos):
    super()._handle_mouse_release(mouse_pos)
    if ui_state.started or self._running:
      return
    self._running = True
    self._result = None
    self.set_value(tr("checking..."))
    self.set_rotate_icon(True)

    def run():
      try:
        self._result = check_usbgpu()
      finally:
        self._running = False

    threading.Thread(target=run, name="usbgpu-check", daemon=True).start()

  def _update_state(self):
    super()._update_state()
    if not self._running and self.get_value() == tr("checking..."):
      self.set_rotate_icon(False)
      self.set_value(tr("no errors") if self._result is None else localize_hardware_status(self._result))
    self.set_enabled(not ui_state.started and not self._running)


class UsbGpuLayoutMici(NavScroller):
  def __init__(self):
    super().__init__()
    self._next_labels = 0.
    compile_button = BigButton(tr("compile model"), tr("keep ignition on"),
                               gui_app.texture("icons_mici/settings/device/reboot.png", 64, 70))
    compile_button.set_visible(lambda: not ui_state.usbgpu_compiled)
    compile_button.set_enabled(lambda: not ui_state.started)
    compile_button.set_click_callback(self._force_compile)
    self.choices = ModelChoices(ui_state.is_offroad, ui_state.params)
    self.group_button = BigButton(tr("Model list"), self.choices.group_text(), scroll=True)
    self.group_button.set_visible(lambda: not self.choices.managing)
    self.group_button.set_click_callback(self.choices.next_group)
    self.downloads = BigButton(tr("Downloaded models"), self.choices.management_text(), scroll=True)
    self.downloads.set_click_callback(self.choices.toggle_downloads)
    self.search = BigButton(tr("Search models"), "", scroll=True)
    self.search.set_click_callback(self._search)
    empty = BigButton(tr("No matching models"), "")
    empty.set_enabled(False)
    empty.set_visible(lambda: not self.choices.visible_models)
    self.role = BigButton(tr("Primary driving model after reboot"), self.choices.primary_text(), scroll=True)
    self.role.set_enabled(ui_state.is_offroad)
    self.role.set_click_callback(self.choices.toggle_primary)
    self.supply = BigButton(tr("Chestnut 12V socket"), self._supply_value(), scroll=True)
    self.supply.set_visible(lambda: policy.C4)
    self.supply.set_enabled(ui_state.is_offroad)
    self.supply.set_click_callback(self._confirm_supply)
    self.model_buttons = []
    for big, key, name in self.choices.items:
      button = BigButton(name, "", scroll=True)
      button.set_visible(lambda b=big, k=key: self.choices.includes(b,k))
      button.set_enabled(lambda k=key: self.choices.can_choose(k))
      button.set_click_callback(lambda b=big, k=key: self._model_action(b, k))
      self.model_buttons.append((button, big, key))
    self._scroller.add_widgets([self.supply, self.downloads, self.group_button, self.search, empty, self.role, *(b for b, _, _ in self.model_buttons),
                                UsbGpuInfoLayout(), CheckUsbGpuButton(), compile_button])

  @staticmethod
  def _supply_value():
    rated = policy.direct_rating()
    return f"{rated} W · GPU <= {policy.DIRECT_PPT[rated]} W" if rated else tr("Local model")

  def _confirm_supply(self):
    if not policy.C4 or not ui_state.is_offroad():
      return
    # Prime the read-only subscriptions before the driver confirms. Never
    # wait for carState or Panda on the UI event thread.
    from openpilot.selfdrive.alpamayo.carrot import parking_mode, strictly_parked
    if parking_mode(ui_state.params) == 'powered_park':
      strictly_parked(ui_state.params, 'powered_park')

    def save(value):
      try:
        policy.save_direct_rating(ui_state.params, value)
      except (ValueError, OSError):
        gui_app.push_widget(BigDialog(tr("Chestnut 12V socket"), tr("Park and check the socket rating.")))
      self.supply.set_value(self._supply_value())

    def confirm(text):
      text = text.strip()
      if text not in ('0', '120', '150', '180'):
        gui_app.push_widget(BigDialog(tr("Chestnut 12V socket"), tr("Read the 12V outlet label. Enter 120, 150, 180 or 0 to disable.")))
        return
      watts = int(text)
      title = tr("Local model") if watts == 0 else f'{tr("Direct 12V cable")} · {watts} W'
      icon = gui_app.texture("icons_mici/settings/device/reboot.png", 64, 70)
      gui_app.push_widget(BigConfirmationDialog(title, icon, lambda: save(watts), red=bool(watts)))

    # A suggestion only. The parked confirmation is required for a power grant.
    preset = policy.suggested_rating(get_usbgpu_device() is not None)
    gui_app.push_widget(BigInputDialog(tr("12V label (W) or 0 to disable"), str(preset or ""), confirm_callback=confirm))

  def _model_action(self, big, key):
    if not self.choices.managing:
      return self.choices.choose(big, key)
    if not self.choices.can_choose(key):
      return
    icon = gui_app.texture("icons_mici/settings/network/new/trash.png", 64, 64)
    title = tr("Delete download") + " · " + self.choices.download_name(key)
    gui_app.push_widget(BigConfirmationDialog(title, icon, lambda: self.choices.remove(big, key), red=True))

  def _search(self):
    gui_app.push_widget(BigInputDialog(tr("Search models"), self.choices.query, minimum_length=0, confirm_callback=self.choices.set_query))

  def _update_state(self):
    super()._update_state()
    now = time.monotonic()
    if now < self._next_labels:
      return
    self._next_labels = now + .25
    self.group_button.set_value(self.choices.group_text())
    self.downloads.set_value(self.choices.management_text())
    self.search.set_value(self.choices.query or tr("All models"))
    self.role.set_value(self.choices.primary_text())
    for button, big, key in self.model_buttons:
      if self.choices.includes(big, key):
        button.set_value((tr("External") if big else tr("Internal")) + " · " + self.choices.status(big, key))

  @staticmethod
  def _force_compile():
    def reboot():
      path = active_usbgpu_compiled_path()
      if path is not None:
        Path(get_manifest_path(path)).unlink(missing_ok=True)
      ui_state.params.put_bool("DoReboot", True, block=True)

    icon = gui_app.texture("icons_mici/settings/device/reboot.png", 64, 70)
    gui_app.push_widget(BigConfirmationDialog(tr("slide to reboot and compile"), icon, reboot, exit_on_confirm=False))
