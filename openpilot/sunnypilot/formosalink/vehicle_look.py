"""Which car the owner sees on the website: the model, color and wrap of the cockpit. A picture only, never used to drive."""
import json
from pathlib import Path


def vehicle_look(params, settings_path):
  """Names from fixed lists only. None: unknown, or a car without a model, which the website shows as the generic one."""
  from openpilot.selfdrive.ui.own_car import own_car, own_paint
  from openpilot.selfdrive.ui.own_wrap import wrap_text
  try:
    settings = json.loads(Path(settings_path).read_bytes())
  except (OSError, ValueError):
    settings = {}
  if not isinstance(settings, dict):
    settings = {}
  name = params.get("CarName")
  name = name.decode(errors="replace") if isinstance(name, bytes) else name
  choice, paint = settings.get("vision_vehicle_model"), own_paint(settings.get("vision_vehicle_color"))
  return {"car_model": own_car(name, choice if isinstance(choice, str) else "auto"), "car_color": None if paint is None else f"#{paint:06x}",
          "car_wrap": wrap_text(settings.get("vision_vehicle_wrap"))}  # '' without one: the site sees that there is a wrap center
