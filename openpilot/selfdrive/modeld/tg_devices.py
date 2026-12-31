"""Which device the inputs of the compiled models live on, even with a damaged file.

A power cut during the build can leave tg_input_devices.json empty. Both models stopped at it then, and without the driving model the
calibration stayed at 0 %. The file only repeats what the build uses on every device, so the defaults replace it. This is not part of
helpers.py because a change there compiles every model again.
"""
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.modeld import helpers


def get_tg_input_devices(process_name: str, usbgpu: bool):
  try:
    return helpers.get_tg_input_devices(process_name, usbgpu)
  except (OSError, ValueError, KeyError, TypeError):
    cloudlog.exception("tg_input_devices.json cannot be used, going on with the defaults")
    return helpers._default_tg_input_devices(process_name, usbgpu)
