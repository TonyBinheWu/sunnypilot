from openpilot.common.constants import CV
from openpilot.common.realtime import DT_MDL
from .constants import BLINKER_LEFT, BLINKER_RIGHT

OPENS = .8         # m that the edge of the road goes back a little further ahead
OPENS_KPH = 25.


def junction_begins(side, v_kph, turn_expected):
  """In the lane beside the curb a side road opens late. Waiting until it is 4 m wide told the model of a right turn 4.7 s after the turn
  signal, when the car was already in the junction (EV6, 2027-01-01). There is no lane to change to, and the curb goes back or the model itself
  sees a turn coming: that is enough at low speed."""
  return (v_kph < OPENS_KPH and not side.lane_available and not side.edge_available
          and (side.dist_to_edge_far - side.dist_to_edge > OPENS or turn_expected))


def classify_maneuver_type(blinker_state: int,
                           carstate,
                           side,                 # SideState
                           turn_desire_state: bool,
                           atc_type: str,
                           old_type: str):
  if blinker_state == 0:
    return "none"

  v_kph = carstate.vEgo * CV.MS_TO_KPH
  accel = carstate.aEgo

  score_turn = 0
  if v_kph < 30.0:
    score_turn += 1
  elif v_kph < 40.0 and accel < -1.0:
    score_turn += 1

  # 차로 없고 edge 여유도 없으면 turn 가산
  if v_kph < 40.0 and (not side.lane_available) and (not side.edge_available):
    score_turn += 1

  # 차선이 잘 안 보이면(교차로 등)
  if v_kph < 40.0 and side.lane_exist_count.counter < int(0.5 / DT_MDL):
    score_turn += 1

  if turn_desire_state:
    score_turn += 1

  if atc_type in ("turn left", "turn right"):
    score_turn += 2
  elif atc_type in ("fork left", "fork right", "atc left", "atc right"):
    score_turn -= 2

  edge_far = side.dist_to_edge_far > 4.0

  if score_turn >= 2:
    # The route knows its turns without seeing them open
    if edge_far or atc_type in ("turn left", "turn right") or junction_begins(side, v_kph, turn_desire_state):
      return "turn"
    return old_type
  return "lane_change"
