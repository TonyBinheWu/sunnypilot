import pytest
import itertools
import numpy as np

from openpilot.common.parameterized import parameterized_class
from openpilot.common.params import UnknownKeyName
from openpilot.cereal import log
from openpilot.selfdrive.car.cruise import VCruiseHelper, CRUISE_LONG_PRESS, V_CRUISE_MIN, V_CRUISE_MAX, V_CRUISE_INITIAL, IMPERIAL_INCREMENT
from openpilot.cereal import car
from openpilot.common.constants import CV

ButtonEvent = car.CarState.ButtonEvent
ButtonType = car.CarState.ButtonEvent.Type


@pytest.mark.parametrize("step", range(1, 11))
@pytest.mark.parametrize("metric", [True, False])
def test_long_press_repeats_from_current_set_speed(step, metric):
  helper = VCruiseHelper(car.CarParams(pcmCruise=False))
  helper.refresh_long_press_step({"CruiseResLongPressStep": step})
  helper.v_cruise_kph = 50
  state = car.CarState(cruiseState={"available": True})
  for button, sign in ((ButtonType.accelCruise, 1), (ButtonType.decelCruise, -1)):
    start = helper.v_cruise_kph
    state.buttonEvents = [ButtonEvent(type=button, pressed=True)]
    helper.update_v_cruise(state, True, metric)
    state.buttonEvents = []
    for frame in range(1, CRUISE_LONG_PRESS * 2 + 1):
      helper.update_v_cruise(state, True, metric)
      assert helper.v_cruise_cluster_kph == helper.v_cruise_kph == start + sign * step * (frame // CRUISE_LONG_PRESS)
    state.buttonEvents = [ButtonEvent(type=button, pressed=False)]
    helper.update_v_cruise(state, True, metric)
    assert helper.v_cruise_kph == start + sign * 2 * step


@pytest.mark.parametrize("step", [None, 0, -1, 11, True])
def test_invalid_hold_step_uses_default(step):
  helper = VCruiseHelper(car.CarParams())
  helper.refresh_long_press_step({"CruiseResLongPressStep": step})
  assert helper.long_press_step_kph == 5


def test_hold_step_live_refresh_with_old_key_table(tmp_path):
  class OldParams:
    def get(self, key):
      raise UnknownKeyName(key)

    def get_param_path(self, key):
      return tmp_path / key

  params = OldParams()
  helper = VCruiseHelper(car.CarParams())
  for saved, expected in ((None, 5), (b"10", 10), (b"2", 2), (b"99", 5), (b"broken", 5)):
    if saved is not None:
      params.get_param_path("CruiseResLongPressStep").write_bytes(saved)
    helper.refresh_long_press_step(params)
    assert helper.long_press_step_kph == expected


@pytest.mark.parametrize("button,sign", [(ButtonType.accelCruise, 1), (ButtonType.decelCruise, -1)])
@pytest.mark.parametrize("duration,increment", [(49, 1), (50, 3), (51, 3), (99, 3), (100, 6), (101, 6)])
def test_release_at_hold_boundary(button, sign, duration, increment):
  helper = VCruiseHelper(car.CarParams(pcmCruise=False))
  helper.long_press_step_kph = 3
  helper.v_cruise_kph = 103
  state = car.CarState(cruiseState={"available": True})
  state.buttonEvents = [ButtonEvent(type=button, pressed=True)]
  helper.update_v_cruise(state, True, True)
  state.buttonEvents = []
  for _ in range(duration - 1):
    helper.update_v_cruise(state, True, True)
  state.buttonEvents = [ButtonEvent(type=button, pressed=False)]
  helper.update_v_cruise(state, True, True)
  assert helper.v_cruise_kph == 103 + sign * increment


@pytest.mark.parametrize("button,start,expected", [(ButtonType.accelCruise, 143, V_CRUISE_MAX), (ButtonType.decelCruise, 12, V_CRUISE_MIN)])
def test_hold_respects_cruise_limits(button, start, expected):
  helper = VCruiseHelper(car.CarParams(pcmCruise=False))
  helper.long_press_step_kph = 10
  helper.v_cruise_kph = start
  helper.button_timers[button] = CRUISE_LONG_PRESS
  helper.button_change_states[button]["enabled"] = True
  helper.update_v_cruise(car.CarState(cruiseState={"available": True}), True, True)
  assert helper.v_cruise_kph == expected


@pytest.mark.parametrize("button", [ButtonType.accelCruise, ButtonType.decelCruise])
def test_hold_respects_factory_cruise(button):
  helper = VCruiseHelper(car.CarParams(pcmCruise=True))
  state = car.CarState(cruiseState={"available": True, "speed": 20., "speedCluster": 20.})
  state.buttonEvents = [ButtonEvent(type=button, pressed=True)]
  helper.update_v_cruise(state, True, True)
  state.buttonEvents = []
  for _ in range(2 * CRUISE_LONG_PRESS):
    helper.update_v_cruise(state, True, True)
    assert helper.v_cruise_cluster_kph == helper.v_cruise_kph == 72.


@pytest.mark.parametrize("available", [True, False])
def test_interrupted_hold_cannot_repeat_after_reengagement(available):
  helper = VCruiseHelper(car.CarParams(pcmCruise=False))
  state = car.CarState(cruiseState={"available": True})
  state.buttonEvents = [ButtonEvent(type=ButtonType.accelCruise, pressed=True)]
  helper.update_v_cruise(state, True, True)
  state.buttonEvents = []
  state.cruiseState.available = available
  helper.update_v_cruise(state, False, True)
  state.cruiseState.available = True
  helper.v_cruise_kph = 50
  for _ in range(2 * CRUISE_LONG_PRESS):
    helper.update_v_cruise(state, True, True)
    assert helper.v_cruise_kph == 50


def run_cruise_simulation(cruise, e2e, personality, t_end=20., cruise_planner=0):
  from openpilot.selfdrive.test.longitudinal_maneuvers.maneuver import Maneuver
  man = Maneuver(
    '',
    duration=t_end,
    initial_speed=max(cruise - 1., 0.0),
    lead_relevancy=True,
    initial_distance_lead=100,
    cruise_values=[cruise],
    prob_lead_values=[0.0],
    breakpoints=[0.],
    e2e=e2e,
    personality=personality,
    cruise_planner=cruise_planner,
    ideal_accel=True,  # isolate planner convergence from the test Honda's actuator PID
  )
  valid, output = man.evaluate()
  assert valid
  return output[-1, 3]


@parameterized_class(("e2e", "personality", "speed", "cruise_planner"), itertools.product(
                      [True, False], # e2e
                      log.LongitudinalPersonality.schema.enumerants, # personality
                      [5,35], [0,1])) # speed, existing or sunnypilot release planner
class TestCruiseSpeed:
  def test_cruise_speed(self):
    print(f'Testing {self.speed} m/s')
    cruise_speed = float(self.speed)

    simulation_steady_state = run_cruise_simulation(cruise_speed, self.e2e, self.personality, cruise_planner=self.cruise_planner)
    assert simulation_steady_state == pytest.approx(cruise_speed, abs=.01), f'Did not reach {self.speed} m/s'


# TODO: test pcmCruise
@parameterized_class(('pcm_cruise',), [(False,)])
class TestVCruiseHelper:
  def setup_method(self):
    self.CP = car.CarParams(pcmCruise=self.pcm_cruise)
    self.v_cruise_helper = VCruiseHelper(self.CP)
    self.reset_cruise_speed_state()

  def reset_cruise_speed_state(self):
    # Two resets previous cruise speed
    for _ in range(2):
      self.v_cruise_helper.update_v_cruise(car.CarState(cruiseState={"available": False}), enabled=False, is_metric=False)

  def enable(self, v_ego, experimental_mode):
    # Simulates user pressing set with a current speed
    self.v_cruise_helper.initialize_v_cruise(car.CarState(vEgo=v_ego), experimental_mode)

  def test_adjust_speed(self):
    """
    Asserts speed changes on falling edges of buttons.
    """

    self.enable(V_CRUISE_INITIAL * CV.KPH_TO_MS, False)

    for btn in (ButtonType.accelCruise, ButtonType.decelCruise):
      for pressed in (True, False):
        CS = car.CarState(cruiseState={"available": True})
        CS.buttonEvents = [ButtonEvent(type=btn, pressed=pressed)]

        self.v_cruise_helper.update_v_cruise(CS, enabled=True, is_metric=False)
        assert pressed == (self.v_cruise_helper.v_cruise_kph == self.v_cruise_helper.v_cruise_kph_last)

  def test_rising_edge_enable(self):
    """
    Some car interfaces may enable on rising edge of a button,
    ensure we don't adjust speed if enabled changes mid-press.
    """

    # NOTE: enabled is always one frame behind the result from button press in controlsd
    for enabled, pressed in ((False, False),
                             (False, True),
                             (True, False)):
      CS = car.CarState(cruiseState={"available": True})
      CS.buttonEvents = [ButtonEvent(type=ButtonType.decelCruise, pressed=pressed)]
      self.v_cruise_helper.update_v_cruise(CS, enabled=enabled, is_metric=False)
      if pressed:
        self.enable(V_CRUISE_INITIAL * CV.KPH_TO_MS, False)

      # Expected diff on enabling. Speed should not change on falling edge of pressed
      assert not pressed == self.v_cruise_helper.v_cruise_kph == self.v_cruise_helper.v_cruise_kph_last

  def test_resume_in_standstill(self):
    """
    Asserts we don't increment set speed if user presses resume/accel to exit cruise standstill.
    """

    self.enable(0, False)

    for standstill in (True, False):
      for pressed in (True, False):
        CS = car.CarState(cruiseState={"available": True, "standstill": standstill})
        CS.buttonEvents = [ButtonEvent(type=ButtonType.accelCruise, pressed=pressed)]
        self.v_cruise_helper.update_v_cruise(CS, enabled=True, is_metric=False)

        # speed should only update if not at standstill and button falling edge
        should_equal = standstill or pressed
        assert should_equal == (self.v_cruise_helper.v_cruise_kph == self.v_cruise_helper.v_cruise_kph_last)

  def test_set_gas_pressed(self):
    """
    Asserts pressing set while enabled with gas pressed sets
    the speed to the maximum of vEgo and current cruise speed.
    """

    for v_ego in np.linspace(0, 100, 101):
      self.reset_cruise_speed_state()
      self.enable(V_CRUISE_INITIAL * CV.KPH_TO_MS, False)

      # first decrement speed, then perform gas pressed logic
      expected_v_cruise_kph = self.v_cruise_helper.v_cruise_kph - IMPERIAL_INCREMENT
      expected_v_cruise_kph = max(expected_v_cruise_kph, v_ego * CV.MS_TO_KPH)  # clip to min of vEgo
      expected_v_cruise_kph = float(np.clip(round(expected_v_cruise_kph, 1), V_CRUISE_MIN, V_CRUISE_MAX))

      CS = car.CarState(vEgo=float(v_ego), gasPressed=True, cruiseState={"available": True})
      CS.buttonEvents = [ButtonEvent(type=ButtonType.decelCruise, pressed=False)]
      self.v_cruise_helper.update_v_cruise(CS, enabled=True, is_metric=False)

      # TODO: fix skipping first run due to enabled on rising edge exception
      if v_ego == 0.0:
        continue
      assert expected_v_cruise_kph == self.v_cruise_helper.v_cruise_kph

  def test_initialize_v_cruise(self):
    """
    Asserts allowed cruise speeds on enabling with SET.
    """

    for experimental_mode in (True, False):
      for v_ego in np.linspace(0, 100, 101):
        self.reset_cruise_speed_state()
        assert not self.v_cruise_helper.v_cruise_initialized

        self.enable(float(v_ego), experimental_mode)
        assert V_CRUISE_INITIAL <= self.v_cruise_helper.v_cruise_kph <= V_CRUISE_MAX
        assert self.v_cruise_helper.v_cruise_initialized
