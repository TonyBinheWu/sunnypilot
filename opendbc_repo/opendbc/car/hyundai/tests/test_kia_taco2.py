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
  assert json.dumps(catalog['menu']).count('KiaTaco2Torque') == 1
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
      assert low == (330, 10, 10) and high == (330, 2, 3)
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
  settings['KiaTaco2Torque'] = 1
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

  assert [command() for _ in range(100)] == [min(192, 2*i) for i in range(1, 101)]
  settings['KiaTaco2Torque'] = 0  # no live switch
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
def test_custom_cap_and_fault(monkeypatch, model):
  ctrl, cs, cc, settings = camera(monkeypatch, model, True)
  settings['CustomSteerMax'] = 160
  assert [step(ctrl, cs, cc)[0].torqueOutputCan for _ in range(200)][-1] == 160
  cs.out.canValid = False
  assert step(ctrl, cs, cc)[0].torqueOutputCan == 0
  cs.out.canValid = True
  assert step(ctrl, cs, cc)[0].torqueOutputCan == 2
  cs.out.steerFaultTemporary = True
  assert step(ctrl, cs, cc)[0].torqueOutputCan == 0


def test_old_params_build_preserves_camera_mapping(monkeypatch):
  ctrl, cs, cc, _ = camera(monkeypatch, CAR.KIA_EV6)
  params = carcontroller.Params()
  get_bool = params.get_bool

  def old_get_bool(key):
    if key == "KiaTaco2Torque":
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
