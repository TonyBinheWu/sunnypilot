import os

from openpilot.system.hardware import HARDWARE

BIG_UI_OVERRIDE = os.getenv('BIG', '0') == '1'


def uses_big_layout() -> bool:
  return HARDWARE.get_device_type() in ('tici', 'tizi') or BIG_UI_OVERRIDE
