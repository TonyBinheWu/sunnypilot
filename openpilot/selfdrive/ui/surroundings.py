"""Which places around us are taken, for the 3D views of the device and the cockpit. Display only.

Every vehicle that is drawn covers its own place. This adds the rest: what stands beside the road, why a lane change waits, where somebody
comes up from behind, how the lines of our lane are painted and in which lane we are. A place without a mark is not known to be free.
"""
from math import hypot, isfinite

from openpilot.common.forced_offroad import fresh
from openpilot.common.lane_change_notice import direction_name
from openpilot.selfdrive.controls.lib.desire_lib.lane_guard import CARS, FAULTS, coming
from openpilot.selfdrive.ui.lane_place import LanePlace

STILL_MOST = 16
AHEAD, ASIDE = (3., 45.), (1.4, 7.)  # m from the front bumper and to the side in which the car's camera tells what stands
SAME = 1.8                  # m, one thing from two sensors


def still(tracks):
  """(forward from the bumper, right) of what has not been seen driving, nearest first."""
  rows = [(p.dRel, -p.yRel) for p in tracks.standing if isfinite(p.dRel) and isfinite(p.yRel)]
  rows += [(p.dRel, -p.yRel) for p in tracks.points if str(p.radarSource) == 'corner180' and str(p.motion) == 'stands' and p.measured
           and AHEAD[0] < p.dRel < AHEAD[1] and ASIDE[0] < abs(p.yRel) < ASIDE[1]]
  found = []
  for d, y in sorted(rows, key=lambda row: hypot(*row)):
    if not any(hypot(d - a, y - b) < SAME for a, b in found):
      found.append((round(d, 1), round(y, 1)))
  return found[:STILL_MOST]


class Surroundings:
  def __init__(self):
    self.place = LanePlace()

  def update(self, sm, now, lanes=None):
    """lanes: how many the map has for our way. The same keys always, so that both screens can rely on them."""
    result = {'marks': [0, 0], 'still': [], 'hold': None, 'lane': None}
    car = sm['carState'] if fresh(sm, 'carState', .5, now) and sm['carState'].canValid and not sm['carState'].canTimeout else None
    model = sm['modelV2'] if fresh(sm, 'modelV2', .5, now) else None
    if car is None or model is None:
      self.place.reset()
      return result
    meta = model.meta
    marks = result['marks'] = [int(getattr(meta, 'leftLaneMark', 0)), int(getattr(meta, 'rightLaneMark', 0))]
    changing = str(meta.laneChangeState) in ('laneChangeStarting', 'laneChangeFinishing')
    place = self.place.update(now, lanes, model, marks, changing)
    if lanes and lanes > 1 and str(car.gearShifter) == 'drive':
      result['lane'] = [place[0] if place else 0, lanes]
    tracks = sm['liveTracks'] if fresh(sm, 'liveTracks', .35, now) else None
    if tracks is not None and any(getattr(tracks.errors, name) for name in FAULTS):
      tracks = None
    if tracks is not None:
      result['still'] = still(tracks)
    why, side = getattr(meta, 'laneChangeHold', ''), direction_name(meta.laneChangeDirection)
    if why and side and why not in ('push', 'slow', 'expired'):  # nobody is in the way
      seconds = float(getattr(meta, 'laneChangeHoldSeconds', 0.))
      hold = result['hold'] = {'side': side, 'why': str(why), 'seconds': round(seconds, 1), 'at': None}
      if why == 'coming' and tracks is not None:
        row = coming(tracks.behind, car.vEgo, car.steeringAngleDeg)[side == 'right']
        if row is not None:  # its middle and how much faster it is
          hold['at'] = [round(-row[1] - CARS, 1), round(row[2], 1)]
    return result
