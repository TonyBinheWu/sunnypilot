from types import SimpleNamespace
import pytest

from openpilot.cereal import log
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper


@pytest.fixture(params=['left', 'right'])
def traffic_fsm(request, monkeypatch):
  from openpilot.cereal import car
  from openpilot.selfdrive.controls.lib import desire_helper
  from openpilot.selfdrive.controls.lib.desire_lib.corner_traffic import CornerTraffic
  from openpilot.selfdrive.modeld.constants import ModelConstants

  monkeypatch.setattr(desire_helper, 'Params', lambda: SimpleNamespace(get_bool=lambda _key: False))
  monkeypatch.setattr(desire_helper, 'CommandReader', lambda *_: SimpleNamespace(read=lambda allowed: None))
  monkeypatch.setattr(desire_helper, 'read_json', lambda *_: {})
  helper = DesireHelper()
  monkeypatch.setattr(helper, '_update_params_periodic', lambda: None)
  direction = request.param
  sign = 1 if direction == 'left' else -1
  side = getattr(helper, direction)
  cs = car.CarState.new_message(canValid=True, gearShifter='drive', vEgo=20.)
  md = log.ModelDataV2.new_message()
  xs = [float(i * 2) for i in range(len(ModelConstants.T_IDXS))]
  md.laneLines = [{'x': xs, 'y': [y] * len(xs)} for y in (-5.4, -1.8, 1.8, 5.4)]
  md.roadEdges = [{'x': xs, 'y': [y] * len(xs)} for y in (-8., 8.)]
  md.laneLineProbs = [1.] * 4
  md.orientationRate.z = [0.] * len(xs)
  md.meta.desireState = [1.] + [0.] * 7
  nav = SimpleNamespace(atcType='', carrotCmdIndex=0, carrotCmd='', carrotArg='')
  radar = log.RadarState.new_message()
  tracks = car.RadarData.new_message()
  gate = CornerTraffic()
  now = 1_000_000_000

  def step(*, lamp=True, bsd=False, corner=False, valid=True, equipped=True, torque=False, probability=.5):
    nonlocal now
    now += 50_000_000
    md.frameId += 1
    setattr(cs, direction + 'Blinker', lamp)
    setattr(cs, direction + 'Blindspot', bsd)
    cs.steeringPressed = torque
    cs.steeringTorque = 200. * sign if torque else 0.
    if equipped:
      tracks.cornerScanMonoTime = now
      tracks.points = [{'measured': True, 'radarSource': 'corner235', 'dRel': 0., 'yRel': 3.3 * sign}] if corner else []
      helper.left.corner_clear, helper.right.corner_clear = gate.update(tracks, now, now, valid)
    helper.update(cs, md, True, probability, nav, radar)
    return helper.lane_change_state

  return SimpleNamespace(step=step, helper=helper, side=side, car=cs,
                         desire=getattr(log.Desire, 'laneChange' + direction.title()))


@pytest.mark.parametrize('first_clear', ['corner', 'bsd'])
def test_lane_change_waits_for_both_independent_sources(traffic_fsm, first_clear):
  f = traffic_fsm
  for _ in range(10):
    assert f.step(lamp=False, bsd=True, corner=True) == log.LaneChangeState.off
  assert f.step(bsd=True, corner=True) == log.LaneChangeState.preLaneChange
  for _ in range(45):  # longer than both the BSD hold and corner clearance confirmation
    assert f.step(bsd=first_clear == 'corner', corner=first_clear == 'bsd') == log.LaneChangeState.preLaneChange
    assert f.helper.desire == log.Desire.none
  assert f.side.corner_clear is (first_clear == 'corner')
  for _ in range(45):
    if f.step() == log.LaneChangeState.laneChangeStarting:
      break
  assert f.side.corner_clear and f.helper.desire == f.desire
  for _ in range(4):
    assert f.step(bsd=True, corner=True) == log.LaneChangeState.laneChangeStarting
    assert f.helper.desire == f.desire
  for _ in range(20):
    if f.step(bsd=True, corner=True, probability=0.) == log.LaneChangeState.laneChangeFinishing:
      break
  assert f.helper.lane_change_state == log.LaneChangeState.laneChangeFinishing and f.helper.desire == f.desire


def test_lane_change_stays_pending_when_the_occupied_source_switches(traffic_fsm):
  f = traffic_fsm
  for _ in range(10):
    f.step(lamp=False)
  for tick in range(95):
    # Each source clears for long enough to qualify, but they never clear together.
    oem = tick < 45 or tick >= 90
    assert f.step(bsd=oem, corner=not oem, torque=True) == log.LaneChangeState.preLaneChange
    assert f.helper.desire == log.Desire.none


@pytest.mark.parametrize('policy', [-1, 0, 1])
@pytest.mark.parametrize('block', ['bsd', 'corner', 'unknown'])
def test_current_warning_or_unknown_corner_blocks_matching_driver_torque(traffic_fsm, policy, block):
  f = traffic_fsm
  f.helper.laneChangeBsd = policy
  for _ in range(10):
    f.step(lamp=False)
  warnings = dict(bsd=block == 'bsd', corner=block == 'corner', valid=block != 'unknown', torque=True)
  for _ in range(10):
    assert f.step(**warnings) == log.LaneChangeState.preLaneChange
    assert f.helper.desire == log.Desire.none
  # Releasing the physical intent while blocked must not queue a future change.
  assert f.step(lamp=False, **warnings) == log.LaneChangeState.off
  for _ in range(45):
    assert f.step(lamp=False) == log.LaneChangeState.off
    assert f.helper.desire == log.Desire.none


def test_lane_change_waits_for_who_comes_from_behind(traffic_fsm):
  f = traffic_fsm
  f.step(lamp=False, equipped=False)
  f.side.coming = 3.2, 31., 9.7
  for _ in range(40):
    assert f.step(equipped=False, torque=True) == log.LaneChangeState.preLaneChange
  assert f.helper.hold_reason() == ('coming', 3.2) and f.helper.waiting_for_side_traffic(True, True)
  f.side.coming = 0., 0., 0.
  assert f.helper.hold_reason()[0] == 'beside'
  f.side.coming = None
  for _ in range(45):
    if f.step(equipped=False) == log.LaneChangeState.laneChangeStarting:
      break
  assert f.helper.desire == f.desire and f.helper.hold_reason() == ('', 0.)
  f.side.coming = 0., 0., 0.  # one that has started goes on
  assert f.step(equipped=False) == log.LaneChangeState.laneChangeStarting


def test_every_wait_has_its_reason(traffic_fsm):
  from openpilot.selfdrive.controls.lib.desire_lib.constants import LaneChangeState
  f = traffic_fsm
  f.step(lamp=False, equipped=False)
  for _ in range(10):
    f.step(equipped=False, bsd=True)
  assert f.helper.hold_reason()[0] == 'beside'
  f.step(equipped=False)
  why, seconds = f.helper.hold_reason()
  assert (why, 1. < seconds <= 2.) in (('recent', True), ('beside', False), ('beside', True)) and f.helper.hold_numbers() == (0., 0.)
  for _ in range(20):
    f.step(equipped=False)
  assert f.helper.hold_reason()[0] == 'recent'
  f.helper.lane_change_state = LaneChangeState.preLaneChange
  f.side.bsd_hold_counter, f.side.lane_available, f.side.edge_available, f.side.lane_width, f.side.dist_to_edge = 0, False, False, 2.04, 1.2
  assert f.helper.hold_reason() == ('narrow', 0.) and f.helper.hold_numbers()[0] == pytest.approx(2.04)
  f.helper.lane_change_state, f.helper.expired = LaneChangeState.off, 1.
  assert f.helper.hold_reason() == ('expired', 0.) and f.helper.hold_numbers() == (0., 0.)


def test_a_nudge_is_asked_for_only_when_it_is_needed(traffic_fsm):
  f = traffic_fsm
  f.helper.laneChangeNeedTorque = 1
  f.step(lamp=False, equipped=False)
  for _ in range(20):
    f.step(equipped=False)
  assert f.helper.lane_change_state == log.LaneChangeState.preLaneChange and f.helper.hold_reason() == ('push', 0.)
  f.step(equipped=False, torque=True)
  assert f.helper.hold_reason() == ('', 0.)


@pytest.mark.parametrize('mode,code,starts', [(3, 10, True), (3, 11, False), (3, 14, False), (3, 21, False), (0, 11, True), (0, 21, False), (1, 11, False)])
def test_line_rules(traffic_fsm, monkeypatch, mode, code, starts):
  from openpilot.selfdrive.controls.lib import desire_helper
  f, clock = traffic_fsm, [100.]
  monkeypatch.setattr(desire_helper.time, 'monotonic', lambda: clock[0])
  f.helper.laneLineCheck = mode
  states = []
  for i in range(80):
    clock[0] += .05
    f.car.leftLaneLine = f.car.rightLaneLine = code
    f.car.laneLineInfoMonoTime = int(clock[0] * 1e9)
    states.append(f.step(lamp=i > 40, equipped=False))
    if states[-1] == log.LaneChangeState.laneChangeStarting:
      break
  assert (states[-1] == log.LaneChangeState.laneChangeStarting) == starts
  if not starts:
    assert f.helper.hold_reason()[0] == {11: 'solid', 14: 'double', 21: 'yellow'}[code]


def test_a_lamp_that_stays_on_changes_lanes_once_the_line_gets_dashed(traffic_fsm, monkeypatch):
  from openpilot.selfdrive.controls.lib import desire_helper
  f, clock = traffic_fsm, [100.]
  monkeypatch.setattr(desire_helper.time, 'monotonic', lambda: clock[0])
  f.helper.laneLineCheck = 3
  began = None
  for i in range(700):  # 20 s beside a solid line, longer than seven flashes
    clock[0] += .05
    f.car.leftLaneLine = f.car.rightLaneLine = 11 if i < 400 else 10
    f.car.laneLineInfoMonoTime = int(clock[0] * 1e9)
    if f.step(lamp=i > 20, equipped=False) == log.LaneChangeState.laneChangeStarting:
      began = i
      break
  assert began is not None and 400 < began < 520


def test_a_car_that_tells_no_lines_is_not_held_by_the_line_rules(traffic_fsm):
  f = traffic_fsm
  f.helper.laneLineCheck = 3
  f.step(lamp=False, equipped=False)
  assert any(f.step(equipped=False) == log.LaneChangeState.laneChangeStarting for _ in range(45))


def test_vehicle_without_corner_source_still_uses_factory_blindspot(traffic_fsm):
  f = traffic_fsm
  for _ in range(10):
    f.step(lamp=False, equipped=False)
  for _ in range(10):
    assert f.step(bsd=True, equipped=False, torque=True) == log.LaneChangeState.preLaneChange
  assert f.side.corner_clear is True
  for _ in range(45):
    if f.step(equipped=False) == log.LaneChangeState.laneChangeStarting:
      break
  assert f.helper.desire == f.desire


def make_car_state(left_blinker=False):
  return SimpleNamespace(
    canValid=True,
    leftBlinker=left_blinker,
    rightBlinker=False,
    vEgo=20.0,
    aEgo=0.0,
    trailerConnected=False,
    steeringTorque=0.0,
    steeringPressed=False,
  )


class TestDesireHelperDriverIntent:
  def setup_method(self):
    self.helper = DesireHelper()
    self.helper._update_params_periodic = lambda: None
    self.helper._process_sides = lambda car, model, radar: None
    self.helper._check_desire_state = lambda model, car, maneuver: None
    self.helper.laneChangeNeedTorque = 0
    self.helper.laneChangeBsd = 0
    self.helper.laneLineCheck = 0

    side = self.helper.left
    side.lane_available = True
    side.edge_available = False
    side.dist_to_edge_far = 2.0
    side.lane_change_available_geom = True
    side.lane_change_available = True
    side.side_object_detected = False
    side.bsd_hold_counter = 0
    side.lane_line_info_mod = 0
    side.lane_line_info_edge_detect = False
    side.lane_change_available_released = False
    side.lane_available_trigger = False
    side.lane_appeared = False
    side.lane_exist_count.counter = 10

    self.carrot_man = SimpleNamespace(
      atcType="fork left",
      carrotCmdIndex=0,
      carrotCmd="",
      carrotArg="",
    )

  def update(self, left_blinker=False, lateral_active=True):
    self.helper.update(
      make_car_state(left_blinker),
      SimpleNamespace(),
      lateral_active,
      0.1,
      self.carrot_man,
      SimpleNamespace(),
    )

  def test_driver_blinker_rearms_lane_change_while_atc_desire_is_already_active(self):
    # The first ATC frame is intentionally ignored when its type changes.
    self.update()

    # ATC keeps the combined desire high while lateral control leaves the FSM off.
    self.update(lateral_active=False)
    assert self.helper.prev_desire_enabled
    assert self.helper.lane_change_state == log.LaneChangeState.off

    # A new physical blinker request must be treated as fresh driver intent even
    # though the combined ATC/driver desire has no rising edge.
    self.update(left_blinker=True)
    assert self.helper.lane_change_state == log.LaneChangeState.preLaneChange

    self.update(left_blinker=True)
    assert self.helper.lane_change_state == log.LaneChangeState.laneChangeStarting

  def test_atc_desire_alone_does_not_rearm_lane_change(self):
    self.update()
    self.update(lateral_active=False)

    self.update()

    assert self.helper.lane_change_state == log.LaneChangeState.off

  @pytest.mark.parametrize('block', ['inactive', 'can', 'speed', 'trailer'])
  def test_bluetooth_lane_request_rejected_by_existing_gates(self, block):
    state = make_car_state()
    state.canValid = block != 'can'
    state.vEgo = 0 if block == 'speed' else 20
    state.trailerConnected = block == 'trailer'
    self.carrot_man.atcType = ''
    seen = []
    self.helper.bluetooth_commands = SimpleNamespace(read=lambda allowed: seen.append(allowed))
    self.helper.update(state, SimpleNamespace(), block != 'inactive', .1, self.carrot_man, SimpleNamespace())
    assert seen == [False]
    assert self.helper.lane_change_state == log.LaneChangeState.off

  def test_bluetooth_lane_request_does_not_skip_blindspot(self):
    self.carrot_man.atcType = ''
    self.helper.laneChangeBsd = 1
    self.helper.left.bsd_hold_counter = 10
    self.helper.left.lane_change_available = False
    self.helper.bluetooth_commands = SimpleNamespace(read=lambda allowed: 'laneLeft' if allowed else None)
    self.update()
    self.update()
    assert self.helper.lane_change_state != log.LaneChangeState.laneChangeStarting

  @pytest.mark.parametrize("direction", ["left", "right"])
  @pytest.mark.parametrize("block", [None, "above_threshold", "blindspot", "both", "steering", "inactive", "stale", "large_model"])
  def test_low_speed_physical_indicator_turn(self, direction, block):
    self.helper.lane_turn_selected = True
    self.carrot_man.atcType = ''
    state = make_car_state()
    state.vEgo = 8.88 if block != "above_threshold" else 9.
    state.leftBlinker = direction == "left" or block == "both"
    state.rightBlinker = direction == "right" or block == "both"
    state.leftBlindspot = state.rightBlindspot = block == "blindspot"
    state.steeringPressed = block == "steering"
    self.helper.update(state, SimpleNamespace(), block != "inactive", .1, self.carrot_man, SimpleNamespace(),
                       indicator_valid=True, assistant_valid=block != "stale", small_model=block != "large_model")
    desired = log.Desire.turnLeft if direction == 'left' else log.Desire.turnRight
    assert (self.helper.desire == desired) == (block is None)

  @pytest.mark.parametrize("kph,expected", [(19., True), (21., False)])
  def test_the_turn_speed_can_be_lowered(self, kph, expected):
    self.helper.lane_turn_selected, self.helper.lane_turn_speed = True, 20 / 3.6
    self.carrot_man.atcType = ''
    state = make_car_state()
    state.vEgo, state.leftBlinker = kph / 3.6, True
    state.rightBlinker = state.leftBlindspot = state.steeringPressed = False
    self.helper.update(state, SimpleNamespace(), True, .1, self.carrot_man, SimpleNamespace(), indicator_valid=True, assistant_valid=True)
    assert (self.helper.desire == log.Desire.turnLeft) == expected


@pytest.mark.parametrize('case', ['edge', 'off', 'large_model', 'lane', 'unsure', 'wide', 'unknown'])
def test_a_lane_change_does_not_start_towards_a_road_edge(traffic_fsm, case):
  f, left = traffic_fsm, traffic_fsm.side.name == 'left'
  f.helper.road_edge_enabled = case != 'off'
  md = next(c.cell_contents for c in f.step.__closure__ if type(c.cell_contents).__name__ == '_DynamicStructBuilder' and hasattr(c.cell_contents, 'laneLines'))
  outer, edge = (0, 0) if left else (3, 1)
  xs = list(md.roadEdges[edge].x)
  md.roadEdges[edge].y = [(-1 if left else 1) * (4.6 if case != 'wide' else 6.)] * len(xs)
  probs = [1.] * 4
  probs[outer] = .8 if case == 'lane' else .05
  md.laneLineProbs = probs
  md.roadEdgeStds = [] if case == 'unknown' else [.9, .9] if case == 'unsure' else [.2, .2]
  if case == 'large_model':
    update = f.helper.update
    f.helper.update = lambda *a, **k: update(*a, **k, small_model=False)
  for _ in range(30):
    f.step(lamp=False)
  assert f.side.lane_available  # the paved shoulder is wide enough for the older check
  states = [f.step() for _ in range(20)]
  assert (log.LaneChangeState.laneChangeStarting in states) == (case != 'edge')
  if case == 'edge':
    assert f.step(torque=True) == log.LaneChangeState.preLaneChange and f.helper.desire == log.Desire.none
    probs[outer] = .9  # a lane opens
    md.laneLineProbs = probs
    assert log.LaneChangeState.laneChangeStarting in [f.step() for _ in range(15)]


def test_a_started_lane_change_is_not_broken_off(traffic_fsm):
  f, left = traffic_fsm, traffic_fsm.side.name == 'left'
  f.helper.road_edge_enabled = True
  for _ in range(10):
    f.step(lamp=False)
  while f.step() != log.LaneChangeState.laneChangeStarting:
    pass
  f.helper.road_edges[0 if left else 1].blocked = True
  f.side.road_edge_blocked = True
  assert f.step() == log.LaneChangeState.laneChangeStarting
