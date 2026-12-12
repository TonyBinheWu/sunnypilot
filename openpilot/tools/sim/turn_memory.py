"""Offline turn intent diagnostic. Run with python -m openpilot.tools.sim.turn_memory PATH_TO_RLOG > local.csv.

The 12 s window is an observation hypothesis. A confirmed request says nothing about right of way.
No input is sent to the model, planner or car. Keep output private along with the source log.
"""
import argparse
import csv
import math
import sys
from dataclasses import dataclass
from pathlib import Path

HORIZON = 12.0
MAX_GAP = 0.25
TURNS = {"turnLeft": "left", "turnRight": "right"}


@dataclass
class Observer:
  side: str = ""
  last: float | None = None
  start: float = 0.
  canceled: bool = False

  def update(self, t: float, lamp: str, request: str = "", *, blocked: bool = False, driver: bool = False,
             enabled: bool = True, fresh: bool = True, completed: bool = False, changed_route: bool = False) -> str:
    gap = self.last is not None and not 0 < t - self.last <= MAX_GAP
    self.last = t
    if fresh and not lamp and math.isfinite(t):
      self.canceled = False
      self.side = ""
      return "empty"

    if (gap or not math.isfinite(t) or lamp not in ("left", "right") or (self.side and lamp != self.side)
        or driver or not enabled or not fresh or completed or changed_route or (request and request != lamp)
        or (self.side and t - self.start >= HORIZON)):
      # After cancellation do not re-arm on a held indicator.
      self.canceled = self.canceled or bool(self.side)
      self.side = ""
      return "cleared"
    if self.canceled:
      return "empty"
    if not self.side:
      if not request or blocked:
        return "empty"
      self.side = lamp
      self.start = t
    if blocked:
      return "blocked"
    return "confirmed" if request == self.side else "pending"


def replay(messages):
  """Compare recorded requests with side occupancy reconstructed at model cadence.

  Route changes and turn completion are not inferred from an rlog. A steady lamp alone
  cannot start or confirm a turn. The reconstructed guard assumes normal BSD hold.
  """
  from openpilot.selfdrive.controls.lib.desire_lib.side_state import SideState

  sides = {name: SideState(name) for name in ("left", "right")}
  latest = {}
  observer = Observer()
  origin = None
  services = ("carState", "carControl", "radarState")
  for msg in messages:
    key = msg.which()
    if key in services:
      latest[key] = msg
      continue
    if key != "modelV2":
      continue
    if origin is None:
      origin = msg.logMonoTime
    t = (msg.logMonoTime - origin) / 1e9
    fresh = msg.valid and all(k in latest and latest[k].valid and 0 <= msg.logMonoTime - latest[k].logMonoTime <= MAX_GAP * 1e9 for k in services)
    if not fresh or not latest["carState"].carState.canValid:
      observer.update(t, "", fresh=False)
      sides = {name: SideState(name) for name in sides}
      yield (round(t, 3), "unavailable", "", "", "", "", "", "", "")
      continue

    cs, cc, radar = latest["carState"].carState, latest["carControl"].carControl, latest["radarState"].radarState
    model = msg.modelV2
    lamp = "both" if cs.leftBlinker and cs.rightBlinker else "left" if cs.leftBlinker else "right" if cs.rightBlinker else ""
    for name, side in sides.items():
      suffix = name.capitalize()
      side.update_obstacles(cs.vEgo, getattr(radar, "lead" + suffix), getattr(cs, name + "Blindspot"), False,
                            radar_objects=getattr(radar, "leads" + suffix))
    selected = sides.get(lamp)
    blocked = bool(selected and (selected.side_object_detected or selected.bsd_hold_counter or selected.bsd_detected_now))
    desire = str(model.meta.desire)
    request = TURNS.get(desire, "" if desire == "none" else "other")
    state = observer.update(t, lamp, request, blocked=blocked, driver=cs.steeringPressed, enabled=cc.latActive)
    scores = model.meta.desireState
    idx = {"left": 1, "right": 2}.get(lamp)
    score = scores[idx] if idx is not None and len(scores) > idx else ""
    yield (round(t, 3), state, lamp, desire, blocked, cs.steeringPressed, cc.latActive, score, model.action.desiredCurvature)


def main():
  from openpilot.tools.lib.logreader import LogReader

  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("rlog", type=Path)
  args = parser.parse_args()
  if not args.rlog.is_file():
    parser.error("Expected a local rlog file")
  writer = csv.writer(sys.stdout, lineterminator="\n")
  writer.writerow(("seconds", "observation", "lamp", "desire", "side_blocked", "driver", "lat_active", "turn_score", "model_curvature"))
  writer.writerows(replay(LogReader(str(args.rlog.resolve()), sort_by_time=True)))


if __name__ == "__main__":
  main()
