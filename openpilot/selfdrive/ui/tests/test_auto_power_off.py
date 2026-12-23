from unittest.mock import Mock

import pyray as rl
import pytest

from openpilot.selfdrive.ui.widgets import auto_power_off as apo


class Store(dict):
  def get(self, key, return_default=False):
    return dict.get(self, key, 60 if return_default else None)

  def put(self, key, value):
    self[key] = value


def test_saved_value_from_the_web_stays_a_choice():
  setting = apo.PowerOffTime(Store({apo.PARAM: 90}))
  assert setting.current() == 90 and 90 in setting.choices()
  setting.save(0)
  assert setting.params[apo.PARAM] == 0
  assert setting.choices() == list(apo.PRESETS)


def test_labels_are_distinct():
  labels = [apo.label(m) for m in range(0, 3001)]
  assert len(set(labels)) == len(labels)


@pytest.mark.parametrize("saved", [60, 90])
def test_c4_page_selects_with_one_tap(monkeypatch, saved):
  from openpilot.selfdrive.ui import device_design
  monkeypatch.setattr(device_design, "tile", Mock())
  params = Store({apo.PARAM: saved})
  choices = apo.auto_power_off_page(params).choices
  choices._render(rl.Rectangle(8, 65, 520, 167))
  assert saved in choices.targets
  for box in choices.targets.values():
    assert box.width >= 90 and box.height >= 75 and box.x + box.width <= 528.1 and box.y + box.height <= 232.1
  box = choices.targets[0]
  point = rl.Vector2(box.x + box.width / 2, box.y + box.height / 2)
  choices._handle_mouse_press(point)
  choices._handle_mouse_release(point)
  assert params[apo.PARAM] == 0
