"""Door locks, doors, tailgate and mirrors for the owner's website, as selfdrive/car/body_state.py wrote them down. Shown only, nothing is controlled from there."""
import json
import math
from pathlib import Path
import time

FILE = Path("/dev/shm/carrot-body-state.json")
DOORS = ("fl", "fr", "rl", "rr")


def body_report(file=FILE, clock=None, wall=time.time):
  """{} for a car that does not tell. Otherwise one field, as a report holds a limited number of them:
  [when it was seen, its age in seconds, locked, tailgate, mirrors, the doors fl fr rl rr open]. None: not known."""
  try:
    data = json.loads(file.read_bytes())
    stamp, doors = data["stamp"], data["doors"]
    age = (clock() if clock else time.clock_gettime(time.CLOCK_BOOTTIME)) - stamp
    if type(stamp) not in (int, float) or not math.isfinite(age) or age < -1:
      return {}
    flag = lambda value: value if type(value) is bool else None  # noqa: E731
    word = lambda value, known: value if value in known else None  # noqa: E731
    age = max(0., age)
    return {"body_state": [round(wall() - age), round(age, 1), flag(data["locked"]), word(data["tailgate"], ("closed", "open", "moving")), word(data["mirrors"], ("open", "folded")), *(flag(doors[name]) for name in DOORS)]}
  except (OSError, ValueError, KeyError, TypeError, AttributeError):
    return {}
