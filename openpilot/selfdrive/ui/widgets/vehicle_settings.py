"""The saved vehicles on the device itself, and a short note when a drive started with the settings of another one."""
import os
import time

from openpilot.common import vehicle_settings as store
from openpilot.common.forced_offroad import get_service
from openpilot.system.ui.lib.multilang import tr, tr_noop

TITLE = tr_noop("Vehicle settings")
DESCRIPTION = tr_noop("Settings change by themselves when a saved car is recognized at the start of a drive. Names can be changed in Carrot Web.")
SAVE = tr_noop("Save this car")
IN_P = tr_noop("This car can be saved now. Turn the car off to use another one")
PROBLEMS = {'park_required': tr_noop("Turn the car off first"), 'not_in_p': tr_noop("Shift to P and disengage first"), 'vehicle_unavailable': tr_noop("Turn the car on once so it is recognized"),
            'vehicle_limit': tr_noop("No more cars can be saved")}


def name_of(vehicle):
  return vehicle['name'].replace('_', ' ')


class SavedVehicles:
  """Read once a second at most."""
  def __init__(self, params):
    self.params = params
    self.next_read = 0.
    self.value = {'auto': True, 'active': None, 'present': None, 'limit': store.MAX_VEHICLES, 'vehicles': []}
    self.problem = ''
    self.next_gear, self.in_p = 0., False

  def refresh(self):
    if time.monotonic() >= self.next_read:
      self.next_read = time.monotonic() + 1
      try:
        self.value = store.summary(self.params)
      except Exception:  # noqa: BLE001 - an unreadable CarParams must not stop the screen
        pass
    return self.value

  def parked(self):
    return self.params.get_bool('IsOffroad') and not self.params.get_bool('IsOnroad')

  def can_save(self):
    """In P too. Settings of another car are only loaded with the ignition off, the running drive has read some already."""
    if self.parked():
      return True
    if time.monotonic() >= self.next_gear:
      self.next_gear = time.monotonic() + .25
      try:
        state = get_service().status()
        self.in_p = not state['reason']
      except Exception:  # noqa: BLE001 - without vehicle data nothing can be changed
        self.in_p = False
    return self.in_p

  def choices(self):
    """(id, name, second line), the one in use first. An empty id saves the present car."""
    value = self.refresh()
    rows = sorted(value['vehicles'], key=lambda v: (v['id'] != value['active'], -v['used']))
    result = [(v['id'], name_of(v), tr("In use") if v['id'] == value['active'] else v['platform'].replace('_', ' ')) for v in rows]
    present = value['present']
    if present and not present['saved'] and len(rows) < value['limit']:
      result.append(('', tr(SAVE), present['platform'].replace('_', ' ')))
    return result

  def active_name(self):
    value = self.refresh()
    return next((name_of(v) for v in value['vehicles'] if v['id'] == value['active']), '')

  def choose(self, ident):
    if ident and ident == self.refresh()['active']:
      return
    try:
      self.next_gear = 0.  # as it is now, not as it was drawn
      if not (self.parked() if ident else self.can_save()):
        raise store.VehicleSettingsError('park_required' if ident else 'not_in_p')
      if ident:
        store.act(self.params, 'load', ident=ident)
      else:
        store.act(self.params, 'save', name=(self.value['present'] or {}).get('platform', '').replace('_', ' '))
      self.problem = ''
    except (store.VehicleSettingsError, OSError) as exc:
      self.problem = tr(PROBLEMS.get(getattr(exc, 'code', ''), tr_noop("Nothing was changed")))
    self.next_read = 0.

  def hint(self):
    if self.problem:
      return self.problem
    if not self.choices():
      return tr(PROBLEMS['vehicle_unavailable'])
    if self.parked():
      return tr(DESCRIPTION)
    return tr(PROBLEMS['not_in_p'] if not self.can_save() else IN_P if self.choices()[-1][0] == '' else PROBLEMS['park_required'])


def vehicle_settings_item(params):
  """C3X"""
  from openpilot.system.ui.lib.application import gui_app
  from openpilot.system.ui.widgets import DialogResult
  from openpilot.system.ui.widgets.list_view import button_item
  from openpilot.system.ui.widgets.option_dialog import MultiOptionDialog
  cars = SavedVehicles(params)

  def choose():
    options = {}
    for ident, name, detail in cars.choices():
      options[f'{name} · {detail}' if name in options or not ident else name] = ident
    if not options:
      return

    def done(result):
      if result == DialogResult.CONFIRM and dialog.selection in options:
        cars.choose(options[dialog.selection])

    dialog = MultiOptionDialog(tr(TITLE), list(options), cars.active_name(), callback=done)
    gui_app.push_widget(dialog)

  item = button_item(lambda: tr(TITLE), lambda: tr("SELECT"), cars.hint, callback=choose, enabled=lambda: cars.can_save() and bool(cars.choices()))
  item.action_item.set_value(cars.active_name)
  return item


def vehicle_settings_page(params):
  """C4"""
  import pyray as rl
  from openpilot.selfdrive.ui.device_design import BASE, INK, MINT, SELECTED, TILE, caption, grid_cells
  from openpilot.selfdrive.ui.mici.layouts.settings.navigation import DeviceTouchMenu, SettingsDetail
  from openpilot.system.ui.widgets.nav_widget import NavWidget
  cars = SavedVehicles(params)

  class Choices(DeviceTouchMenu):
    background = BASE
    page = 0

    def activate(self, key):
      if key == 'more':
        self.page += 1
      else:
        cars.choose(key)

    def _render(self, rect):
      choices, hint = cars.choices(), 26
      grid = rl.Rectangle(rect.x, rect.y, rect.width, rect.height - hint)
      if len(choices) > 6:  # five and the way to the others
        pages = (len(choices) + 4) // 5
        start = self.page % pages * 5
        choices = [*choices[start:start + 5], ('more', tr("More"), f'{self.page % pages + 1}/{pages}')]
      self.targets.clear()
      for (ident, name, detail), box in zip(choices, grid_cells(grid, max(4, len(choices)), 2 if len(choices) <= 4 else 3, 8), strict=False):
        self.targets[ident] = box
        chosen = ident == cars.value['active'] or ident == self._pressed_target
        rl.draw_rectangle_rounded(box, .16, 4, SELECTED if chosen else TILE)
        caption(rl.Rectangle(box.x + 8, box.y + box.height * .12, box.width - 16, box.height * .48), name, 25, MINT if chosen or not ident else INK)
        caption(rl.Rectangle(box.x + 8, box.y + box.height * .56, box.width - 16, box.height * .32), detail, 18, (169, 186, 200, 255))
      caption(rl.Rectangle(rect.x, rect.y + rect.height - hint + 4, rect.width, hint - 4), cars.hint(), 17, (169, 186, 200, 255))

  class VehiclePage(SettingsDetail, NavWidget):
    def __init__(self):
      super().__init__()
      self.init_settings_header(TITLE)
      self.choices = self._child(Choices())
      self.choices.set_enabled(lambda: self.enabled and not self.is_dismissing)

    def _render_body(self, rect):
      self.choices.render(rl.Rectangle(rect.x + 8, rect.y + 7, rect.width - 16, rect.height - 13))

  return VehiclePage()


class VehicleNotice:
  """Once, for some seconds after the start of a drive. A warning always comes first, the note then follows it."""
  SHOWN = 6.
  def __init__(self):
    self.next_read = 0.
    self.text = self.until = None
    self.stamp = 0

  def update(self, started, alert):
    now = time.monotonic()
    if not started:
      self.text = None
    elif now >= self.next_read:
      self.next_read = now + 1
      try:
        written = os.stat(store.PATH).st_mtime_ns
      except OSError:
        written = 0
      if written != self.stamp:
        self.stamp, self.text, self.until = written, store.just_changed(), None
    if self.text is None or alert:
      return None
    if self.until is None:
      self.until = now + self.SHOWN
    if now >= self.until:
      self.text = None
    return self.text

  def draw(self, rect, started, alert):
    shown = self.update(started, alert)
    if shown is None:
      return False
    import pyray as rl
    from openpilot.selfdrive.ui.device_design import INK, MINT, caption
    name, new = shown
    scale = min(rect.width / 536, rect.height / 240)
    width, height = min(rect.width * .8, 330 * scale), 64 * scale
    box = rl.Rectangle(rect.x + (rect.width - width) / 2, rect.y + 53 * scale, width, height)  # below the turn, above the set speed
    rl.draw_rectangle_rounded(box, .3, 8, (8, 20, 33, 235))
    title = tr("New car") if new else tr("Changed to {}").format(name.replace('_', ' '))
    detail = tr("Using the default settings") if new else tr("The settings of this car are in use")
    caption(rl.Rectangle(box.x + 10, box.y + height * .08, width - 20, height * .52), title, round(28 * scale), MINT, centered=True)
    caption(rl.Rectangle(box.x + 10, box.y + height * .56, width - 20, height * .34), detail, round(17 * scale), INK, centered=True)
    return True
