from types import SimpleNamespace
from unittest.mock import Mock

import pyray as rl
import pytest

from openpilot.common import vehicle_settings as store
from openpilot.selfdrive.ui.widgets import vehicle_settings as view


def vehicle(ident, used=0, platform='KIA_EV6'):
  return {'id': ident, 'name': f'Car {ident}', 'platform': platform, 'new': False, 'used': used}


@pytest.fixture
def cars(monkeypatch):
  value = {'auto': True, 'active': 'a', 'present': {'platform': 'KIA_EV6', 'saved': False}, 'limit': 12, 'vehicles': [vehicle('b', 5), vehicle('a', 1), vehicle('c', 9)]}
  calls = []
  monkeypatch.setattr(store, 'summary', lambda params: value)
  monkeypatch.setattr(store, 'act', lambda params, action, **what: calls.append((action, what)))
  params = SimpleNamespace(parked=True)
  params.get_bool = lambda key: params.parked == (key == 'IsOffroad')
  return SimpleNamespace(value=value, calls=calls, params=params, view=view.SavedVehicles(params))


def test_order_and_actions(cars):
  assert [row[0] for row in cars.view.choices()] == ['a', 'c', 'b', '']
  assert cars.view.active_name() == 'Car a'
  cars.view.choose('a')
  assert cars.calls == []
  cars.view.choose('c')
  cars.view.choose('')
  assert cars.calls == [('load', {'ident': 'c'}), ('save', {'name': 'KIA EV6'})]
  cars.value['present']['saved'] = True
  cars.view.next_read = 0.
  assert '' not in [row[0] for row in cars.view.choices()]


@pytest.mark.parametrize('reason', ['park_required', 'moving', 'controls_active', 'vehicle_unavailable', None])
def test_nothing_is_written_while_driving(cars, monkeypatch, reason):
  def service():
    if reason is None:
      raise RuntimeError
    return SimpleNamespace(status=lambda: {'reason': reason})
  monkeypatch.setattr(view, 'get_service', service)
  cars.params.parked = False
  assert cars.view.hint() == view.tr("Shift to P and disengage first")
  cars.view.choose('')
  assert cars.calls == [] and cars.view.hint() == view.tr("Shift to P and disengage first")
  cars.view.choose('c')
  assert cars.calls == [] and cars.view.hint() == view.tr("Turn the car off first")


def test_in_p_the_present_car_can_be_saved_but_no_other_loaded(cars, monkeypatch):
  state = {'reason': ''}
  monkeypatch.setattr(view, 'get_service', lambda: SimpleNamespace(status=lambda: state))
  cars.params.parked = False
  assert cars.view.can_save() and cars.view.hint() == view.tr(view.IN_P)
  cars.view.choose('c')
  assert cars.calls == []
  cars.view.choose('')
  assert cars.calls == [('save', {'name': 'KIA EV6'})]
  state['reason'] = 'park_required'  # out of P since the screen was drawn
  cars.view.choose('')
  assert len(cars.calls) == 1


def test_a_refused_change_is_explained(cars, monkeypatch):
  def refuse(*_, **__):
    raise store.VehicleSettingsError('vehicle_limit')
  monkeypatch.setattr(store, 'act', refuse)
  cars.view.choose('')
  assert cars.view.hint() == view.tr("No more cars can be saved")


@pytest.mark.parametrize('count', [0, 1, 4, 6, 12])
def test_c4_page_has_large_targets_inside_the_screen(cars, monkeypatch, count):
  from openpilot.selfdrive.ui import device_design
  monkeypatch.setattr(device_design, 'caption', Mock())
  monkeypatch.setattr(rl, 'draw_rectangle_rounded', Mock())
  cars.value.update(present=None, vehicles=[vehicle(str(i), i) for i in range(count)], active='0')
  choices = view.vehicle_settings_page(cars.params).choices
  seen = set()
  for _ in range(3):
    choices._render(rl.Rectangle(8, 65, 520, 169))
    assert len(choices.targets) <= 6 and (count > 6 or len(choices.targets) == count)
    for box in choices.targets.values():
      assert box.width >= 90 and box.height >= 60 and box.x + box.width <= 528.1 and box.y + box.height <= 234.1
    seen |= set(choices.targets) - {'more'}
    choices.activate('more') if 'more' in choices.targets else None
  assert len(seen) == count
  if count > 1:
    box = choices.targets[next(k for k in choices.targets if k not in ('0', 'more'))]
    point = rl.Vector2(box.x + 5, box.y + 5)
    choices._handle_mouse_press(point)
    choices._handle_mouse_release(point)
    assert cars.calls[-1][0] == 'load'


def test_note_waits_for_a_warning_and_shows_once(monkeypatch, tmp_path):
  path, clock = tmp_path / 'vehicles.json', [100.]
  path.write_text('{}')
  monkeypatch.setattr(store, 'PATH', str(path))
  monkeypatch.setattr(view.time, 'monotonic', lambda: clock[0])
  monkeypatch.setattr(store, 'just_changed', lambda: ('Family car', False))
  note = view.VehicleNotice()
  assert note.update(False, False) is None
  assert note.update(True, True) is None      # a warning has the screen
  clock[0] += 10
  assert note.update(True, False) == ('Family car', False)
  clock[0] += 5
  assert note.update(True, False) and note.update(True, True) is None
  clock[0] += 2
  assert note.update(True, False) is None
  clock[0] += 30
  assert note.update(True, False) is None     # not again for the same change
