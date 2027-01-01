import ast
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from openpilot.cereal import car
from opendbc.car.hyundai.spas import compatible, SPAS
from opendbc.car.hyundai.values import CAR, HyundaiFlags, HyundaiSafetyFlags


@pytest.mark.parametrize('bus', [0, 1, 4, 5])
@pytest.mark.parametrize('enabled', [False, True])
@pytest.mark.parametrize('valid_spas', [False, True])
def test_actual_enabled_interface_assigns_serializable_flags(bus, enabled, valid_spas):
  source = Path('opendbc_repo/opendbc/car/hyundai/interface.py')
  tree = ast.parse(source.read_text(encoding='utf-8'))
  node = next(n for n in ast.walk(tree) if isinstance(n, ast.If) and 'CanfdBlinkerControl' in ast.unparse(n.test))
  ret = car.CarParams.new_message(brand='hyundai', flags=HyundaiFlags.CANFD.value)
  ret.init('safetyConfigs', 1)
  ret.safetyConfigs[0].safetyModel = 'hyundaiCanfd'
  ns = {'ret': ret, 'params': NS(get_bool=lambda key: enabled), 'compatible': compatible,
            'fingerprint': {bus: SPAS if valid_spas else {0x165:16,0x16a:32}}, 'CAN': NS(ECAN=bus),
            'HyundaiFlags': HyundaiFlags, 'HyundaiSafetyFlags': HyundaiSafetyFlags}
  exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),'exec'),ns)
  with car.CarParams.from_bytes(ret.to_bytes()) as cp:
    assert bool(cp.flags & HyundaiFlags.CANFD_SPAS_BLINKERS)==(enabled and valid_spas)
    assert bool(cp.safetyConfigs[0].safetyParam & HyundaiSafetyFlags.CANFD_SPAS_BLINKERS)==(enabled and valid_spas)


@pytest.mark.parametrize('bus,camera,mode,stalk,ev6,allowed', [
  (0, 1, 0, 8, False, True), (4, 1, 0, 8, True, True), (1, 1, 0, 8, True, False),
  (0, 0, 0, 8, True, False), (0, 1, 1, 8, False, False), (0, 1, 0, 0, True, False),
  (0, 1, 1, 8, True, True), (4, 1, 1, 8, True, True), (0, 0, 1, 8, True, False), (1, 1, 1, 8, True, False), (0, 1, 1, 0, True, False), (0, 1, 2, 8, True, False),
])
def test_kick_requires_camera_wiring_and_supported_mode(bus, camera, mode, stalk, ev6, allowed):
  source = Path('opendbc_repo/opendbc/car/hyundai/interface.py')
  tree = ast.parse(source.read_text(encoding='utf-8'))
  node = next(n for n in ast.walk(tree) if isinstance(n, ast.If) and 'CanfdBlinkerKick' in ast.unparse(n.test))
  ret = car.CarParams.new_message(brand='hyundai', flags=HyundaiFlags.CANFD.value)
  ret.init('safetyConfigs', 1)
  ns = dict(ret=ret, CAR=CAR, candidate=CAR.KIA_EV6 if ev6 else CAR.KIA_EV9, params=NS(get_bool=lambda key: True, get_int=lambda key: mode),
            compatible=compatible, camera_scc=camera, fingerprint={bus: {**SPAS, 0x3C1: stalk}},
            CAN=NS(ECAN=bus), HyundaiFlags=HyundaiFlags, HyundaiSafetyFlags=HyundaiSafetyFlags)
  exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), ns)
  with car.CarParams.from_bytes(ret.to_bytes()) as cp:
    assert bool(cp.flags & HyundaiFlags.CANFD_BLINKER_KICK) == allowed
    assert bool(cp.safetyConfigs[0].safetyParam & HyundaiSafetyFlags.CANFD_SPAS_PIGGYBACK) == (allowed and mode == 1)
    assert bool(cp.safetyConfigs[0].safetyParam & HyundaiSafetyFlags.CANFD_PARK_STEER) == (allowed and mode == 1 and bus == 0)
    assert bool(cp.flags & HyundaiFlags.CANFD_SPAS_BLINKERS) == allowed
    assert bool(cp.safetyConfigs[0].safetyParam & HyundaiSafetyFlags.CANFD_SPAS_BLINKERS) == allowed
