import json
from pathlib import Path

import pytest

from opendbc.car import structs
from opendbc.car.hyundai import carcontroller, kia_taco2
from opendbc.car.hyundai.tests.test_low_speed_steer_reserve import ev6_adas_controller, torque_fixture
from opendbc.car.hyundai.tests.test_steering_handover_controller import step
from opendbc.car.hyundai.values import CAR, HyundaiFlags


def test_setting_is_opt_in():
  root = Path(__file__).resolve().parents[5] / 'openpilot'
  catalog = json.loads((root / 'selfdrive/carrot_settings.json').read_text(encoding='utf-8'))
  setting, = [p for p in catalog['params'] if p['name'] == 'KiaTaco2Torque']
  assert setting['default'] == 0 and setting['control'] == 'toggle' and setting['risk'] == 'high'
  assert json.dumps(catalog['menu']).count('KiaTaco2Torque') == json.dumps(catalog['menu']).count('SteerSpeedBands') == 1
  bands, = [p for p in catalog['params'] if p['name'] == 'SteerSpeedBands']
  assert bands['default'] == 1 and '{"SteerSpeedBands", {PERSISTENT, BOOL, "1"}}' in (root / 'common/params_keys.h').read_text(encoding='utf-8')
  assert '{"KiaTaco2Torque", {PERSISTENT, BOOL, "0"}}' in (root / 'common/params_keys.h').read_text(encoding='utf-8')


def params(model, extra=0):
  cp = structs.CarParams(brand='hyundai', carFingerprint=model, flags=int(model.config.flags | extra), steerControlType='torque',
                         wheelbase=model.config.specs.wheelbase, steerRatio=model.config.specs.steerRatio)
  cp.lateralTuning.init('torque')
  return cp


@pytest.mark.parametrize('model', list(CAR))
def test_registered_platform(model):
  cp = params(model)
  expected = bool(model.name.startswith('KIA_') or cp.flags & HyundaiFlags.CANFD) and not cp.flags & (HyundaiFlags.ANGLE_CONTROL | HyundaiFlags.ALT_LIMITS_2)
  assert kia_taco2.supported(cp) == expected
  if expected:
    low = kia_taco2.profile(cp, 10.999)
    high = kia_taco2.profile(cp, 11.)
    if cp.flags & HyundaiFlags.CANFD:
      assert low == (330, 3, 10) and high == (330, 2, 3)
      assert [kia_taco2.profile(cp, v).maximum for v in (0., 7., 8., 9., 10.)] == [384, 384, 370, 357, 343]
    else:
      assert low == high
      if model in (CAR.KIA_FORTE, CAR.KIA_NIRO_PHEV, CAR.KIA_OPTIMA_H, CAR.KIA_OPTIMA_H_G4_FL, CAR.KIA_SORENTO):
        assert low == (255, 3, 7)
      elif cp.flags & HyundaiFlags.ALT_LIMITS:
        assert low == (270, 2, 3)
      else:
        assert low == (384, 3, 7)
  cp.steerControlType = 'angle'
  assert not kia_taco2.supported(cp)


@pytest.mark.parametrize('field,value', [('passive', True), ('dashcamOnly', True), ('notCar', True), ('brand', 'other'),
                                         ('carFingerprint', 'KIA_UNKNOWN'), ('flags', 0), ('flags', int(HyundaiFlags.CANFD | HyundaiFlags.ANGLE_CONTROL))])
def test_reject_invalid(field, value):
  cp = params(CAR.KIA_EV6)
  setattr(cp, field, value)
  assert not kia_taco2.supported(cp)


def camera(monkeypatch, model, reserve=False):
  cp = params(model, HyundaiFlags.CANFD_HDA2 | HyundaiFlags.CAMERA_SCC)
  controller, cs, cc, settings = torque_fixture(monkeypatch, enabled=reserve, cp=cp)
  settings['SteerSpeedBands'] = 1
  return controller, cs, cc, settings


@pytest.mark.parametrize('model', [CAR.KIA_EV6, CAR.KIA_SORENTO_2024])
@pytest.mark.parametrize('sign', [-1, 1])
@pytest.mark.parametrize('reserve', [False, True])
def test_canfd_scale_slew_and_ceiling(monkeypatch, model, sign, reserve):
  ctrl, cs, cc, settings = camera(monkeypatch, model, reserve)
  cc.actuators.torque = .5 * sign

  def command():
    out, messages = step(ctrl, cs, cc)
    data, = [data for addr, data, bus in messages if addr == 0x12a and bus == 0]
    assert ((int.from_bytes(data, 'little') >> 41) & 0x7ff) - 1024 == out.torqueOutputCan
    return sign * out.torqueOutputCan

  # Panda allows 4 per frame at 25 km/h, once the wheel was left alone for 20 frames
  assert [command() for _ in range(100)] == [min(192, 2*i if i < 20 else 38 + 4*(i - 19)) for i in range(1, 101)]
  settings['SteerSpeedBands'] = 0  # no live switch
  cs.out.vEgoRaw = 11.
  assert [command() for _ in range(10)] == [max(165, 192-3*i) for i in range(1, 11)]
  cs.out.vEgoRaw = 7.
  cc.actuators.torque = sign * 1.5
  assert [command() for _ in range(150)][-1] == 384
  cs.out.steeringPressed, cs.out.steeringTorque = True, -1000 * sign
  assert [command() for _ in range(130)][-1] == 0
  cc.latActive = False
  assert command() == 0


@pytest.mark.parametrize('model', [CAR.KIA_EV6, CAR.KIA_SORENTO_2024])
def test_reserve_does_not_make_the_speed_bands_weaker(monkeypatch, model):
  def trace(reserve):
    ctrl, cs, cc, _ = camera(monkeypatch, model, reserve)
    cs.out.vEgoRaw = 7.
    result = []
    for demand in [.9] * 200 + [-.5] * 100:
      cc.actuators.torque = demand
      result.append(step(ctrl, cs, cc)[0].torqueOutputCan)
    return result
  assert trace(True) == trace(False) and max(trace(True)) == round(.9 * 384)


@pytest.mark.parametrize('model', [CAR.KIA_EV6, CAR.KIA_SORENTO_2024])
def test_torque_starts_from_zero_after_panda_refused_it(monkeypatch, model):
  ctrl, cs, cc, _ = camera(monkeypatch, model)
  cc.actuators.torque = .5

  def command():
    return step(ctrl, cs, cc)[0].torqueOutputCan
  cs.steer_refused_count = 0
  before = [command() for _ in range(100)][-1]
  ctrl.angle_limit_counter = 60
  cs.steer_refused_count = 1
  assert before > 100 and command() == 2 and ctrl.angle_limit_counter <= 1
  for i in range(3):  # refusals of frames that were on their way
    cs.steer_refused_count += 1
    assert command() == 4 + 2 * i
  assert [command() for _ in range(100)][-1] == before
  cs.steer_refused_count += 1
  assert command() == 2


@pytest.mark.parametrize('flags,name,bus', [(HyundaiFlags.CAMERA_SCC, 'LFA', 0), (0, 'LKAS', 0)])
def test_car_state_sees_a_refused_steering_frame(monkeypatch, flags, name, bus):
  from types import SimpleNamespace as NS
  from opendbc.can import CANPacker
  from opendbc.car import Bus
  from opendbc.car.hyundai import carstate, hyundaicanfd
  from opendbc.car.hyundai.values import DBC
  monkeypatch.setattr(hyundaicanfd, 'Params', lambda: NS(get_int=lambda key: int(bool(flags))))
  cp = params(CAR.KIA_EV6, HyundaiFlags.CANFD_HDA2 | flags)
  cp.safetyConfigs = [structs.CarParams.SafetyConfig()]
  state = NS()
  parser = carstate.CarState.get_can_parsers_canfd(state, cp)[Bus.loopback]
  assert parser.bus == bus + 192
  packer = CANPacker(DBC[CAR.KIA_EV6][Bus.pt])

  def seen(now, torque, source):
    address, data, _ = packer.make_can_msg(name, bus, {'TORQUE_REQUEST': torque, 'STEER_REQ': 1})
    parser.update([(now, [(address, data, source)])])
    return any(parser.vl_all[state.steer_refused_msg]['TORQUE_REQUEST'])
  assert state.steer_refused_msg == name
  assert seen(10_000_000, 120, bus + 192) and seen(20_000_000, -3, bus + 192)
  assert not seen(30_000_000, 0, bus + 192)                             # nothing to restart
  assert not seen(40_000_000, 120, bus) and not seen(50_000_000, 120, bus + 128)  # sent normally
  parser.update([(9_000_000_000, [])])
  assert parser.can_valid and not parser.bus_timeout                      # silence is the good case


@pytest.mark.parametrize('model', [CAR.KIA_EV6, CAR.KIA_SORENTO_2024])
def test_custom_cap_and_fault(monkeypatch, model):
  ctrl, cs, cc, settings = camera(monkeypatch, model, True)
  settings['CustomSteerMax'] = 160
  assert [step(ctrl, cs, cc)[0].torqueOutputCan for _ in range(200)][-1] == 160
  cs.out.canValid = False
  assert step(ctrl, cs, cc)[0].torqueOutputCan == 0
  cs.out.canValid = True
  assert step(ctrl, cs, cc)[0].torqueOutputCan == 4  # the wheel stayed calm
  cs.out.steerFaultTemporary = True
  assert step(ctrl, cs, cc)[0].torqueOutputCan == 0


def test_old_params_build_preserves_camera_mapping(monkeypatch):
  ctrl, cs, cc, _ = camera(monkeypatch, CAR.KIA_EV6)
  params = carcontroller.Params()
  get_bool = params.get_bool

  def old_get_bool(key):
    if key == "SteerSpeedBands":
      raise carcontroller.UnknownKeyName(key)
    return get_bool(key)

  monkeypatch.setattr(params, "get_bool", old_get_bool)
  cc.actuators.torque = .5
  assert [step(ctrl, cs, cc)[0].torqueOutputCan for _ in range(100)][-1] == 135
  assert not ctrl.kia_taco2


def test_adas_keeps_request_cut_and_rise(monkeypatch):
  ctrl, cs, cc, settings = ev6_adas_controller(monkeypatch, True)
  settings.update(KiaTaco2Torque=1, CustomSteerDeltaUp=10, MaxAngleFrames=100)
  cs.out.steeringAngleDeg = 100.
  requests = []
  for i in range(200):
    out, messages = step(ctrl, cs, cc)
    data, = [data for addr, data, bus in messages if addr == 0x50 and bus == 0]
    assert out.torqueOutputCan == min(2*(i+1), 384)
    requests.append(bool(data[6] & 0x10))
  assert requests == ([True]*89 + [False]*2)*2 + [True]*18


def tune(**rows):
  return json.dumps(kia_taco2.DEFAULT_TUNE._asdict() | rows)


def test_saved_values_are_used_per_speed_and_odd_ones_are_not():
  cp = params(CAR.KIA_EV6)
  assert kia_taco2.parse(tune()) == kia_taco2.DEFAULT_TUNE
  custom = kia_taco2.parse(tune(maximum=[300, 290, 280, 270, 260, 200], up=[4, 3, 2, 1, 1, 1], down=[9, 8, 7, 6, 5, 4]))
  assert kia_taco2.profile(cp, 0., custom) == (300, 4, 9)
  assert kia_taco2.profile(cp, (28 + 32) / 2 / 3.6, custom) == (285, 3, 8)
  assert kia_taco2.profile(cp, 30., custom) == (200, 1, 4)
  for bad in (None, '', '{', '[]', tune(maximum=[385] * 6), tune(maximum=[384] * 5), tune(up=[2, 2, 2, 2, 2, 3]), tune(down=[2] * 6), tune(up=[True] * 6)):
    assert kia_taco2.parse(bad) == kia_taco2.DEFAULT_TUNE


@pytest.mark.parametrize('sign', [-1, 1])
def test_switch_and_values_reach_the_ev6_on_the_adas_ecu(monkeypatch, sign):
  def last(**changes):
    ctrl, cs, cc, settings = ev6_adas_controller(monkeypatch)
    settings.update(changes)
    cs.out.vEgoRaw, cc.actuators.torque = 5., sign
    trace = [sign * step(ctrl, cs, cc)[0].torqueOutputCan for _ in range(220)]
    cc.actuators.torque = 0.
    return trace[0], trace[-1], trace[-1] - sign * step(ctrl, cs, cc)[0].torqueOutputCan
  assert last(SteerSpeedBands=0) == (2, 270, 3)
  assert last() == (2, 384, 10)
  assert last(SteerSpeedBandValues=tune(maximum=[300] * 6, up=[1] * 6, down=[5] * 6)) == (1, 220, 5)
  assert last(CustomSteerMax=200) == (2, 200, 10)


def test_fast_rise_needs_a_calm_wheel_at_low_speed():
  rise = kia_taco2.PandaRise()
  cs = structs.CarState(steeringTorque=20., wheelSpeeds={k: 5. for k in ('fl', 'fr', 'rl', 'rr')})
  assert [rise.update(cs) for _ in range(20)] == [2] * 19 + [4]
  for speed, expected in ((34 / 3.6, 3), (39.5 / 3.6, 2), (0.2, 2)):
    cs.wheelSpeeds = {k: speed for k in ('fl', 'fr', 'rl', 'rr')}
    assert rise.update(cs) == expected
  cs.wheelSpeeds = {k: 5. for k in ('fl', 'fr', 'rl', 'rr')}
  cs.steeringTorque = 180.
  assert rise.update(cs) == 2
  cs.steeringTorque = 0.
  assert rise.update(cs) == 2
