from types import SimpleNamespace as NS
import pytest

import openpilot.selfdrive.car.hyundai_spas as h
from opendbc.car.hyundai.values import HyundaiFlags, HyundaiSafetyFlags
from opendbc.car.hyundai.spas import checksum, frame, EXTENDED


class Messages(dict):
  pass


def setup(monkeypatch, platform='HYUNDAI_IONIQ_5_PE', piggyback=False):
  monkeypatch.setattr(h, 'CanBus', lambda cp: NS(ECAN=0))
  params = NS(value=0, get_bool=lambda key: False, get_int=lambda key: params.value)
  cp = NS(brand='hyundai', flags=HyundaiFlags.CANFD_SPAS_BLINKERS, passive=False, carFingerprint=platform)
  if piggyback:
    cp.flags |= HyundaiFlags.CANFD_BLINKER_KICK
    cp.safetyConfigs = [NS(safetyParam=int(HyundaiSafetyFlags.CANFD_SPAS_PIGGYBACK))]
    params.value = 1
  sig = h.SpasSignals(cp, params)
  sig.worker = NS(latest=lambda: None, send=lambda value: None)
  cs = NS(
    canValid=True,
    vEgo=0.0,
    gearShifter='park',
    standstill=True,
    turnLampState='dark',
    turnLampPhaseValid=True,
    leftBlinker=False,
    rightBlinker=False,
    blinkerLever=0,
    leftBlinkerStalkCount=0,
    rightBlinkerStalkCount=0,
  )
  sm = Messages(carControl=NS(latActive=False, longActive=False), selfdriveState=NS(active=False, enabled=False), pandaStates=[NS(controlsAllowed=False)])
  for i in range(3):
    setattr(sm['pandaStates'][0], f'canState{i}', NS(busOff=False, errorWarning=False, errorPassive=False,
            totalErrorCnt=0, busOffCnt=0, totalTxLostCnt=0, totalRxLostCnt=0))
  sm.valid = sm.alive = dict.fromkeys(sm, True)
  sm.recv_time = dict.fromkeys(sm, 10.0)
  sig.driver_at = 10.0
  sig.driver_count = 3
  return sig, params, cs, sm


def warm(sig, end=10.):
  for i in range(10):
    for addr in (0x165, 0x16A):
      m = frame(addr, i, None, 0)
      sig.session.observe(addr, 0, m.dat, end-.18 + i * .02)


@pytest.mark.parametrize('setting', [1, 2, 3, 4])
def test_parked_trial_is_one_shot_and_three_seconds(monkeypatch, setting):
  s, p, cs, sm = setup(monkeypatch)
  warm(s)
  s.update(cs, sm, 10.0, True)
  p.value = setting
  # Keep stock fresh until the settings poll; driver data is fresh too.
  warm(s)
  s.settings_at = 0
  sent = s.update(cs, sm, 10.01, True)
  assert sent[0].dat == EXTENDED
  assert s.test_until == 13.01
  assert s.test_direction == ('left' if setting in (1, 3) else 'right')
  assert s.test_pulse == (setting >= 3)


@pytest.mark.parametrize('bad', ['moving', 'drive', 'active', 'controls', 'panda', 'stale', 'can', 'stalk', 'other_hold'])
def test_invalid_trial_edge_is_consumed_without_later_start(monkeypatch, bad):
  s, p, cs, sm = setup(monkeypatch)
  warm(s)
  s.update(cs, sm, 10.0, True)
  p.value = 3
  s.settings_at = 0
  if bad == 'moving':
    cs.vEgo = 0.1
  elif bad == 'drive':
    cs.gearShifter = 'drive'
  elif bad == 'active':
    sm['selfdriveState'].active = True
  elif bad == 'controls':
    sm['carControl'].latActive = True
  elif bad == 'panda':
    sm['pandaStates'][0].controlsAllowed = True
  elif bad == 'stale':
    sm.recv_time['carControl'] = 0
  elif bad == 'can':
    cs.canValid = False
  elif bad == 'stalk':
    s.driver_count = 0
  else:
    s.hold_supported = False
  assert s.update(cs, sm, 10.01, True) == []
  assert s.test_request is None
  cs.vEgo = 0
  cs.gearShifter = 'park'
  cs.canValid = True
  sm['selfdriveState'].active = False
  sm['carControl'].latActive = False
  sm['pandaStates'][0].controlsAllowed = False
  sm.recv_time['carControl'] = 10.0
  s.driver_count = 3
  s.hold_supported = True
  assert s.update(cs, sm, 10.02, True) == []


@pytest.mark.parametrize('confirmed', [False, True])
def test_pulse_removes_spas_direction_and_uses_only_confirmed_hold(monkeypatch, confirmed):
  s, p, cs, sm = setup(monkeypatch)
  p.value = s.test_setting = 3
  s.settings_at = 100
  s.test_request = 'park:1'
  s.test_until = 13.0
  s.test_direction = 'left'
  s.test_pulse = True
  s.test_hold = True
  s.session.state = 'active'
  s.session.request = 'park:1'
  s.session.direction = 'left'
  s.session.started = 9.9
  s.session.duration = 3.0
  s.session.last_update = 9.99
  s.session.previous = 'park:1'
  s.session.keepalive = 11.0
  cs.leftBlinker = confirmed
  s.pulse_started = 9.7
  msgs = s.update(cs, sm, 10.0, True)
  assert next(m for m in msgs if m.address == 0x16A).dat[16] == 0
  assert s.hold_value == (2 if confirmed else 1)


def test_non_hyundai_or_unselected_has_no_worker_or_bus(monkeypatch):
  monkeypatch.setattr(h, 'CanBus', lambda cp: pytest.fail('disabled path accessed CAN'))
  for brand, flags in [('tesla', HyundaiFlags.CANFD_SPAS_BLINKERS), ('hyundai', 0)]:
    s = h.SpasSignals(NS(brand=brand, flags=flags, passive=False, carFingerprint='x'), None)
    assert not s.enabled and s.update(None, None, 10.0, False) == []
    s.observe([(1, [])], 10.0)


def test_driver_override_restores_instead_of_retaining_pulse_hold(monkeypatch):
  s, p, cs, sm = setup(monkeypatch)
  p.value = s.test_setting = 3
  s.settings_at = 100
  s.test_request = 'park:1'
  s.test_until = 13.0
  s.test_direction = 'left'
  s.test_pulse = True
  s.test_hold = True
  s.session.state = 'active'
  s.session.request = 'park:1'
  s.session.direction = 'left'
  s.session.started = 9.9
  s.session.duration = 3.0
  s.session.last_update = 9.99
  s.session.previous = 'park:1'
  s.session.keepalive = 11.0
  cs.leftBlinker = True
  cs.blinkerLever = 1
  sent = s.update(cs, sm, 10.0, True)
  assert s.session.state == 'restore_enable' and s.hold_value == 1
  assert all(m.address == 0x7B1 for m in sent)


def test_actual_idle_stalk_event_counter_is_not_a_cycle_counter(monkeypatch):
  s, _, _, _ = setup(monkeypatch)
  s.driver_count = 0
  s.driver_at = -100.
  data = bytes.fromhex('12b0000000000000')
  for i in range(4):
    s.observe([(1, [(0x3c1, data, 0)])], 10.+i*.2)
  assert s.driver_count == 4 and not s.driver_active
  s.observe([(1, [(0x3c1, bytes([data[0] ^ 1])+data[1:], 0)])], 10.8)
  assert s.driver_count == 0


def test_unrelated_same_address_on_other_bus_cannot_arm_driver_input(monkeypatch):
  s, _, _, _ = setup(monkeypatch)
  s.driver_count = 0
  for i in range(4):
    s.observe([(1, [(0x3c1, bytes.fromhex('12b0000000000000'), 1)])], 10.+i*.2)
  assert s.driver_count == 0


@pytest.mark.parametrize('setting', range(5, 11))
def test_direct_comparison_has_no_uds_and_distinguishes_pulse_hold(monkeypatch, setting):
  s, p, cs, sm = setup(monkeypatch)
  warm(s)
  s.update(cs, sm, 10., True)
  p.value = setting
  s.settings_at = 0
  sent = s.update(cs, sm, 10.01, True)
  assert {m.address for m in sent} == {0x165, 0x16A}
  assert s.session.state == 'idle'
  assert s.direct_cooldown == 40.01
  assert s.hold_value == 1
  direction = 'left' if setting % 2 else 'right'
  setattr(cs, direction+'Blinker', True)
  warm(s, 10.11)
  s.update(cs, sm, 10.11, True)
  warm(s, 10.22)
  s.driver_at = 10.22
  sm.recv_time = dict.fromkeys(sm, 10.22)
  sent = s.update(cs, sm, 10.23, True)
  assert bool(sent) == (setting <= 6)
  assert s.hold_value == ((2 if direction == 'left' else 3) if setting in (7, 8) else 1)
  assert all(m.address in (0x165, 0x16A) for m in sent)
  p.value = 0
  s.settings_at = 0
  assert s.update(cs, sm, 10.24, True) == []
  assert s.hold_value == 1
  p.value = setting
  s.settings_at = 0
  setattr(cs, direction+'Blinker', False)
  assert s.update(cs, sm, 10.25, True) == []  # cooldown


@pytest.mark.parametrize('cause', ['loop_gap', 'panda_rejection'])
def test_direct_trial_stops_on_stall_or_panda_rejection(monkeypatch, cause):
  s, p, cs, sm = setup(monkeypatch)
  warm(s)
  s.update(cs, sm, 10., True)
  p.value = 7
  s.settings_at = 0
  assert len(s.update(cs, sm, 10.01, True)) == 2
  now = 10.24 if cause == 'loop_gap' else 10.04
  warm(s, now)
  sm.recv_time = dict.fromkeys(sm, now)
  s.driver_at = now
  cs.leftBlinker = True
  if cause == 'panda_rejection':
    sm['pandaStates'][0].safetyTxBlocked = 1
  assert s.update(cs, sm, now, True) == []
  assert s.hold_value == 1


@pytest.mark.parametrize('bad', ['moving', 'gear', 'driver', 'stock', 'stale', 'panda', 'lamp', 'unsupported'])
def test_direct_trial_rejects_guard_or_contract_failure(monkeypatch, bad):
  s, p, cs, sm = setup(monkeypatch)
  warm(s)
  s.update(cs, sm, 10., True)
  p.value = 7
  s.settings_at = 0
  if bad == 'moving':
    cs.vEgo = .1
  if bad == 'gear':
    cs.gearShifter = 'drive'
  if bad == 'driver':
    cs.blinkerLever = 1
  if bad == 'stock':
    s.session.stock_direction = 3
  if bad == 'stale':
    sm.recv_time['carControl'] = 0
  if bad == 'panda':
    sm['pandaStates'][0].controlsAllowed = True
  if bad == 'lamp':
    cs.leftBlinker = True
  if bad == 'unsupported':
    s.hold_supported = False
  assert s.update(cs, sm, 10.01, True) == []
  assert s.hold_value == 1


def test_direct_trial_guard_loss_cannot_resume(monkeypatch):
  s, p, cs, sm = setup(monkeypatch)
  warm(s)
  s.update(cs, sm, 10., True)
  p.value = 5
  s.settings_at = 0
  assert len(s.update(cs, sm, 10.01, True)) == 2
  cs.vEgo = .1
  assert s.update(cs, sm, 10.04, True) == []
  cs.vEgo = 0.
  warm(s)
  assert s.update(cs, sm, 10.05, True) == []
  assert s.hold_value == 1


@pytest.mark.parametrize('setting', [7, 8])
@pytest.mark.parametrize('confirmed', [False, True])
def test_ten_second_hold_sends_only_start_pulse_and_expires(monkeypatch, setting, confirmed):
  s, p, cs, sm = setup(monkeypatch)
  warm(s)
  s.update(cs, sm, 10., True)
  p.value = setting
  s.settings_at = 0
  start = 10.01
  assert len(s.update(cs, sm, start, True)) == 2
  assert s.test_until == start+10.
  direction = 'left' if setting == 7 else 'right'
  setattr(cs, direction+'Blinker', confirmed)
  for tick in range(1, 102):
    now = start+tick*.1
    warm(s, now)
    s.driver_at = now
    sm.recv_time = dict.fromkeys(sm, now)
    sent = s.update(cs, sm, now, True)
    if tick >= 3:
      assert sent == []  # no repeated SPAS throughout the hold or after expiry
    assert s.hold_value == ((2 if setting == 7 else 3) if confirmed and tick < 100 else 1)
  assert s.test_request is None  # unchanged selection must not restart


@pytest.mark.parametrize('setting', [11, 12])
def test_phased_start_is_fresh_bounded_then_existing_hold(monkeypatch, setting):
  s, p, cs, sm = setup(monkeypatch)
  warm(s)
  s.update(cs, sm, 10., True)
  p.value = setting
  s.settings_at = 0
  assert s.update(cs, sm, 10.01, True) == []  # cannot send against old stock
  assert s.test_until == pytest.approx(20.01)
  packets = [(a, frame(a, 10, None, 0).dat, 0) for a in (0x165, 0x16A)]
  s.observe([(10_020_000_000, packets)], 10.021)
  sent = s.update(cs, sm, 10.022, True)
  assert [m.address for m in sent] == [0x165, 0x16A]
  assert all(m.dat[2] == 11 for m in sent)
  assert sent[1].dat[16] == (0x60 if setting == 11 else 0x80)
  assert s.hold_value == 1  # no lamp acknowledgement yet
  setattr(cs, ('left' if setting == 11 else 'right')+'Blinker', True)
  for i in range(1, 101):
    now = 10.022+i*.1
    warm(s, now)
    s.stock_received = dict.fromkeys((0x165, 0x16A), now)
    s.driver_at = now
    sm.recv_time = dict.fromkeys(sm, now)
    sent = s.update(cs, sm, now, True)
    assert bool(sent) == (i == 1)
    assert s.hold_value == ((2 if setting == 11 else 3) if now < 20.01 else 1)


@pytest.mark.parametrize('age', [-.001, .006, .020])
def test_phased_start_does_not_send_on_future_or_delayed_stock(monkeypatch, age):
  s, p, cs, sm = setup(monkeypatch)
  warm(s)
  s.update(cs, sm, 10., True)
  p.value = 11
  s.settings_at = 0
  assert s.update(cs, sm, 10.01, True) == []
  warm(s, 10.05)
  s.stock_received = dict.fromkeys((0x165, 0x16A), 10.05-age)
  assert s.update(cs, sm, 10.05, True) == []


@pytest.mark.parametrize('setting', [11, 12])
def test_phased_pulse_uses_new_receipt_once_and_retains_counter_rate(monkeypatch, setting):
  s, p, cs, sm = setup(monkeypatch)
  warm(s)
  s.update(cs, sm, 10., True)
  p.value = setting
  s.settings_at = 0
  s.update(cs, sm, 10.01, True)
  frames = []
  for i in range(30):
    now = 10.02+i*.02
    packets = [(a, frame(a, 10+i, None, 0).dat, 0) for a in (0x165, 0x16A)]
    s.observe([(round(now*1e9), packets)], now+.001)
    s.driver_at = now
    sm.recv_time = dict.fromkeys(sm, now)
    sent = s.update(cs, sm, now+.002, True)
    frames.extend(sent)
    assert s.update(cs, sm, now+.003, True) == []  # same RX cannot retrigger
  assert len(frames) == 50
  for address in (0x165, 0x16A):
    assert [m.dat[2] for m in frames if m.address == address] == list(range(11, 36))


@pytest.mark.parametrize('setting', [13, 14])
def test_phased_continuous_ten_seconds_without_existing_hold(monkeypatch, setting):
  s, p, cs, sm = setup(monkeypatch)
  warm(s)
  s.update(cs, sm, 10., True)
  p.value = setting
  s.settings_at = 0
  assert s.update(cs, sm, 10.01, True) == []
  assert not s.test_pulse and not s.test_hold
  assert s.test_until == pytest.approx(20.01)
  setattr(cs, ('left' if setting == 13 else 'right')+'Blinker', True)
  packets = []
  for i in range(510):
    now = 10.02+i*.02
    stock = [(a, frame(a, (10+i)%256, None, 0).dat, 0) for a in (0x165, 0x16A)]
    s.observe([(round(now*1e9), stock)], now+.001)
    s.driver_at = now
    sm.recv_time = dict.fromkeys(sm, now)
    sent = s.update(cs, sm, now+.002, True)
    assert bool(sent) == (i < 500)
    packets.extend(sent)
    assert s.hold_value == 1
    assert s.update(cs, sm, now+.003, True) == []
  for address in (0x165, 0x16A):
    selected = [m for m in packets if m.address == address]
    assert [m.dat[2] for m in selected] == [(11+i)%256 for i in range(500)]
    if address == 0x16A:
      assert all(m.dat[16] == (0x60 if setting == 13 else 0x80) for m in selected)
  assert s.test_request is None


@pytest.mark.parametrize('field', ['totalErrorCnt', 'busOffCnt', 'totalTxLostCnt', 'totalRxLostCnt', 'errorWarning', 'errorPassive', 'busOff'])
@pytest.mark.parametrize('controller', [0, 1, 2])
def test_direct_trial_stops_on_any_physical_can_health_change(monkeypatch, field, controller):
  s, p, cs, sm = setup(monkeypatch)
  warm(s)
  s.update(cs, sm, 10., True)
  p.value = 5
  s.settings_at = 0
  assert len(s.update(cs, sm, 10.01, True)) == 2
  health = getattr(sm['pandaStates'][0], f'canState{controller}')
  old = getattr(health, field)
  setattr(health, field, True if isinstance(old, bool) else old+1)
  assert s.update(cs, sm, 10.04, True) == []
  assert s.hold_value == 1
  setattr(health, field, old)
  assert s.update(cs, sm, 10.05, True) == []  # no replay after recovery


@pytest.mark.parametrize('fault', ['warning', 'missing'])
def test_direct_trial_never_starts_with_unhealthy_or_missing_can_health(monkeypatch, fault):
  s, p, cs, sm = setup(monkeypatch)
  warm(s)
  s.update(cs, sm, 10., True)
  if fault == 'warning':
    sm['pandaStates'][0].canState2.errorWarning = True
  else:
    del sm['pandaStates'][0].canState2
  p.value = 13
  s.settings_at = 0
  assert s.update(cs, sm, 10.01, True) == []
  assert s.test_request is None


@pytest.mark.parametrize('setting', [15, 16])
@pytest.mark.parametrize('stop', ['expiry', 'can_error', 'moving', 'cancel'])
def test_patch_mode_uses_original_uds_and_continues_without_stock_then_restores(monkeypatch, setting, stop):
  from opendbc.car.hyundai.spas import APRK, PATCH_DISABLE, DEFAULT
  s, p, cs, sm = setup(monkeypatch)
  warm(s)
  s.update(cs, sm, 10., True, 90)
  p.value = setting
  s.settings_at = 0
  assert s.update(cs, sm, 10.01, True, 91)[0].dat == EXTENDED
  assert s.update(cs, sm, 10.06, True, 96)[0].dat == PATCH_DISABLE
  # No ACK and no fresh stock after arm: original protocol still transmits.
  sent = []
  for i in range(97, 1093):
    now = 10.01+(i-91)*.01
    sm.recv_time = dict.fromkeys(sm, now)
    s.driver_at = now
    if stop != 'expiry' and i == 130:
      if stop == 'can_error': sm['pandaStates'][0].canState2.totalErrorCnt += 1
      if stop == 'moving': cs.vEgo = .1
      if stop == 'cancel': p.value = 0; s.settings_at = 0
    batch = s.update(cs, sm, now, True, i)
    sent.extend(batch)
    assert s.hold_value == 1
  assert sent[-1].address == APRK and sent[-1].dat == DEFAULT
  assert sum(m[0] == APRK and m[1] == DEFAULT for m in sent) == 1
  assert any(m[0] == 0x16A and m[1][16] == (0x60 if setting == 15 else 0x80) for m in sent)
  assert s.patch.state == 0 and s.test_request is None


@pytest.mark.parametrize('fault', ['none', 'cancel', 'driver', 'stale', 'error', 'knob', 'timeout'])
def test_stalk_trial_isolated_and_revoked(monkeypatch, fault):
  s, p, cs, sm = setup(monkeypatch)
  warm(s)
  s.driver_data = bytes.fromhex('f880300000000000')
  s.update(cs, sm, 10., True)
  p.value = 17
  s.settings_at = 0
  sent = s.update(cs, sm, 10.01, True)
  assert len(sent) == 1 and sent[0].address == 0x3C1
  assert sent[0].dat.hex() == 'de90304000000000'
  assert s.hold_value == 1 and s.session.state == 'idle'
  assert s.update(cs, sm, 10.02, True) == []
  if fault == 'cancel':
    p.value = 0
    s.settings_at = 0
  elif fault == 'driver':
    cs.blinkerLever = 2
  elif fault == 'stale':
    s.driver_at = 0
  elif fault == 'error':
    sm['pandaStates'][0].canState2.totalErrorCnt = 1
  elif fault == 'knob':
    s.driver_data = bytes(8)
  elif fault == 'timeout':
    s.test_until = 10.05
  sent = s.update(cs, sm, 10.07, True)
  assert bool(sent) == (fault == 'none')
  if fault != 'none':
    assert s.test_request is None
    assert s.update(cs, sm, 10.13, True) == []


@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('gear', ['park', 'reverse'])
@pytest.mark.parametrize('platform', ['KIA_EV6', 'HYUNDAI_IONIQ_5_PE'])
def test_web_lamp_tap_deadline_and_driver_override(monkeypatch, tmp_path, side, gear, platform):
  from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json
  s, _, cs, sm = setup(monkeypatch, platform)
  s.web_indicator.root = tmp_path
  s.web_indicator.started = 9
  warm(s)
  s.update(cs, sm, 10, True)
  cs.gearShifter = gear
  atomic_json(tmp_path / 'request.json', {'stamp': 10.005, 'side': side})
  s.settings_at = 0
  sent = s.update(cs, sm, 10.01, True)
  assert read_json(tmp_path / 'reply.json')['accepted'] is (gear == 'park')
  assert read_json(tmp_path / 'reply.json')['reason'] == (None if gear == 'park' else 'not_in_drive')
  assert s.web_indicator.take(10.02) is None
  if gear == 'park':
    assert sent and s.test_direction == side
    assert s.test_until == pytest.approx(10.005 + h.DURATION)
    assert s.session.duration == h.DURATION
    cs.blinkerLever = 1
    s.update(cs, sm, 10.02, True)
    assert s.test_until == 10.02
  else:
    assert not sent and s.test_request is None

@pytest.mark.parametrize("platform,blocked", [("KIA_EV6", True), ("HYUNDAI_IONIQ_5_PE", False)])
def test_web_tap_ev6_parking_signature(monkeypatch, tmp_path, platform, blocked):
  from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json
  from opendbc.car.hyundai.spas import checksum
  sig, _, cs, sm = setup(monkeypatch, platform)
  sig.web_indicator.root, sig.web_indicator.started = tmp_path, 9.
  warm(sig)
  sig.update(cs, sm, 10., True)
  data = bytearray(frame(0x165, 10, None, 0).dat)
  data[12] = 1
  data[:2] = checksum(0x165, data).to_bytes(2, 'little')
  sig.session.observe(0x165, 0, data, 10.02)
  atomic_json(tmp_path / 'request.json', {'stamp': 10.02, 'side': 'left'})
  sig.settings_at = 0
  sent = sig.update(cs, sm, 10.03, True)
  result = read_json(tmp_path / 'reply.json')
  assert result['accepted'] == (not blocked)
  assert result['reason'] == ('stock_conflict' if blocked else None)
  assert bool(sent) == (not blocked)


@pytest.mark.parametrize("setting,previous,in_progress,reason", [
  (2, 2, False, "another_test_selected"),
  (0, 0, True, "parked_test_in_progress"),
  (0, 2, False, "test_selection_reset"),
])
def test_ev6_web_tap_conflict_reports_controller_snapshot(monkeypatch, tmp_path, setting, previous, in_progress, reason):
  from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json
  sig, params, cs, sm = setup(monkeypatch, "KIA_EV6")
  sig.web_indicator.root = tmp_path
  sig.web_indicator.started = 9.
  sig.test_setting = previous
  params.value = setting
  if in_progress:
    sig.test_request = "park:1"
  atomic_json(tmp_path / "request.json", {"stamp": 10., "side": "left"})
  sig.update(cs, sm, 10., True)
  assert read_json(tmp_path / "reply.json") == {
    "stamp": 10., "accepted": False, "reason": reason, "testSetting": setting, "gear": "park",
  }

@pytest.mark.parametrize("lamp", ["left", "right", "both", "dark", "unknown"])
def test_web_receipt_requires_matching_vehicle_lamp(monkeypatch, tmp_path, lamp):
  from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json
  sig, _, cs, sm = setup(monkeypatch, "KIA_EV6")
  sig.web_indicator.root = tmp_path
  sig.web_indicator.started = 9.
  warm(sig)
  sig.update(cs, sm, 10., True)
  atomic_json(tmp_path / "request.json", {"stamp": 10.005, "side": "left"})
  sig.settings_at = 0
  sig.update(cs, sm, 10.01, True)
  assert read_json(tmp_path / "reply.json")["accepted"]
  assert not (tmp_path / "lamp.json").exists()
  sig.session.enter("active", 10.015)
  cs.turnLampState = lamp
  sig.update(cs, sm, 10.02, True)
  if lamp in ('left', 'dark'):
    assert not (tmp_path / "lamp.json").exists()
    sig.test_until = 10.03
    sig.update(cs, sm, 10.03, True)
  assert read_json(tmp_path / "lamp.json") == {"observed": False, "reason": "lamp_feedback_missing", "flashes": 0, "stamp": 10.005}


@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('interruption', [None, 'gear', 'stale', 'panda', 'extra_flash', 'no_restore', 'no_stock', 'late_stale'])
@pytest.mark.parametrize('kick', [True, False])
def test_web_lamp_completes_exactly_seven_or_interrupts(monkeypatch, tmp_path, side, interruption, kick):
  from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json
  sig, _, cs, sm = setup(monkeypatch, 'KIA_EV6')
  sig.kick = kick
  sig.params.get_bool = lambda key: kick
  sig.web_indicator.root, sig.web_indicator.started = tmp_path, 9.
  warm(sig)
  sig.update(cs, sm, 10., True)
  atomic_json(tmp_path / 'request.json', {'stamp': 10.005, 'side': side})
  sig.settings_at = 0
  sig.update(cs, sm, 10.01, True)
  sig.session.enter('active', 10.015)
  for tick in range(1, 210):
    now = 10.02 + tick*.05
    sig.driver_at = now
    sm.recv_time = dict.fromkeys(sm, now)
    cs.turnLampState = side if tick <= 65 and (tick-1) % 10 < 5 else 'dark'
    if tick == 31:
      if interruption == 'gear':
        cs.gearShifter = 'drive'
      elif interruption == 'stale':
        cs.turnLampPhaseValid = False
      elif interruption == 'panda':
        sm['pandaStates'][0].safetyTxBlocked = 1
    if tick >= 67:
      if interruption != 'no_stock':
        warm(sig, now)
      if tick == 70:
        # Simulate the return of OEM ownership after the seventh falling edge.
        sig.session.enter('restore_stock', now)
        sig.session.restore_ack = interruption != 'no_restore'
      if tick == 74 and interruption == 'extra_flash':
        cs.turnLampState = side
      if tick == 74 and interruption == 'late_stale':
        cs.turnLampPhaseValid = False
    sig.update(cs, sm, now, True)
    report = read_json(tmp_path / 'lamp.json')
    if tick == 66:
      assert not report and sig.session.state.startswith('restore')
    if report:
      break
  assert report['observed'] is (interruption is None)
  assert report['flashes'] == (3 if interruption in ('gear', 'stale', 'panda') else 7)
  if interruption is None:
    assert sig.session.state == 'idle' and sig.session.stock_resumed and now - sig.test_until >= 1.
  elif interruption in ('extra_flash', 'late_stale'):
    assert tick == 74


@pytest.mark.parametrize('stock', [0, 3, 4])
def test_kick_respects_original_lamps_and_latches_off(monkeypatch, stock):
  s, p, cs, sm = setup(monkeypatch)
  s.kick = True
  p.get_bool = lambda key: True
  p.get_int = lambda key: 0 if key == 'CanfdBlinkerKickMode' else 17
  warm(s)
  s.update(cs, sm, 10., True)
  s.session.stock_direction = stock
  s.worker.latest = lambda: dict(stamp=10.01, ok=True, hold=dict(id='a', direction='left'))
  s.worker.close = lambda wait: None
  sent = s.update(cs, sm, 10.01, True)
  assert [m.dat for m in sent] == ([EXTENDED] if not stock else [])
  assert s.test_setting == 0
  p.get_bool = lambda key: False
  s.update(cs, sm, 10.11, True)
  assert s.worker is None and s.kick_disabled
  p.get_bool = lambda key: True
  s.update(cs, sm, 10.22, True)
  assert s.worker is None and s.status == 'kick_disabled'


class Drive:
  """A car on the road whose lamp follows the indicator session, one step per control cycle."""
  def __init__(self, monkeypatch, tmp_path, kick=True, piggyback=False):
    self.sig, self.params, self.cs, self.sm = setup(monkeypatch, 'KIA_EV6', piggyback)
    self.sig.kick = kick
    self.chosen = set()
    self.params.get_bool = lambda key: key in self.chosen if key in ('SignalUntilChanged', 'AutoLaneChange', 'NavLaneChange') else kick
    self.sig.web_indicator.root, self.sig.web_indicator.started, self.root = tmp_path, 9., tmp_path
    self.cs.gearShifter, self.cs.vEgo, self.cs.standstill = 'drive', 20., False
    self.sm['carControl'].latActive = self.sm['selfdriveState'].active = self.sm['pandaStates'][0].controlsAllowed = True
    self.cs.brakePressed = self.cs.gasPressed = self.cs.steeringPressed = False
    self.sm['modelV2'] = NS(meta=NS(laneChangeState='off', laneChangeDirection='none'))
    self.sm.valid = dict.fromkeys(self.sm, True)
    self.sm.alive = dict(self.sm.valid)
    self.now, self.lamp, self.sent = 10., True, []
    self.tick()

  def tick(self, count=1):
    for _ in range(count):
      self.now = round(self.now + .05, 3)
      s, state = self.sig, self.sig.session.state
      s.driver_at = self.now
      self.sm.recv_time = dict.fromkeys(self.sm, self.now)
      if state in ('idle', 'extended', 'restore_stock') or self.sig.kick_mode:
        warm(s, self.now)
      reply = {'extended': b'\x02\x50\x03', 'disable': b'\x02\x68\x03', 'restore_enable': b'\x02\x68\x00', 'restore_default': b'\x02\x50\x01'}.get(state)
      if reply:
        s.session.observe(0x7B9, 0, reply + bytes(8 - len(reply)), self.now)
      lit = state == 'active' and self.lamp and int((self.now - s.session.changed) / .35) % 2 == 0
      self.cs.turnLampState = s.session.direction if lit else 'dark'
      self.sent = s.update(self.cs, self.sm, self.now, True)

  def press(self, side='left', **more):
    from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json
    atomic_json(self.root / 'request.json', {'stamp': self.now + .01, 'side': side, **more})
    self.sig.settings_at = 0
    self.tick()
    return read_json(self.root / 'reply.json')

  def report(self):
    from openpilot.selfdrive.carrot.bluetooth.model import read_json
    return read_json(self.root / 'drive.json', {})

  def until_done(self, limit=800):
    for _ in range(limit):
      if self.report().get('done'):
        return self.report()
      self.tick()
    raise AssertionError('still on')


@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('kick', [True, False])
def test_a_press_while_driving_gives_seven_flashes(monkeypatch, tmp_path, side, kick):
  car = Drive(monkeypatch, tmp_path, kick)
  assert car.press(side) | {'stamp': 0} == {'stamp': 0, 'accepted': True, 'reason': None, 'mode': 'drive'}
  report = car.until_done()
  assert (report['side'], report['flashes'], report['reason']) == (side, 7, 'flashes_done')
  car.tick(60)
  assert car.sig.session.state == 'idle' and car.sig.session.stock_resumed and car.cs.turnLampState == 'dark'
  assert car.press(side)['accepted']  # and again


def test_until_changed_it_waits_for_the_lane_change(monkeypatch, tmp_path):
  car = Drive(monkeypatch, tmp_path)
  car.chosen = {'SignalUntilChanged'}
  meta = car.sm['modelV2'].meta
  meta.laneChangeState, meta.laneChangeDirection = 'preLaneChange', 'left'
  car.press('left')
  car.tick(800)  # 40 s behind a solid line or beside a faster car
  assert not car.report()['done'] and car.report()['flashes'] > 30 and car.report()['untilChanged']
  meta.laneChangeState = 'laneChangeStarting'
  car.tick(80)
  meta.laneChangeState = 'laneChangeFinishing'
  car.tick()
  assert car.report()['reason'] == 'lane_change_done'


def test_the_driver_goes_over_the_line_by_himself(monkeypatch, tmp_path):
  car = Drive(monkeypatch, tmp_path)
  car.chosen = {'SignalUntilChanged'}
  lines = [NS(y=[y]) for y in (-5.2, -1.7, 1.7, 5.2)]
  car.sm['modelV2'] = NS(laneLines=lines, meta=NS(laneChangeState='preLaneChange', laneChangeDirection='right'))
  car.press('right')
  for y in (1.7, 1.2, .8, .3, .9):  # towards the line, it still is the same one
    lines[2].y = [y]
    car.tick(20)
    assert not car.report()['done']
  lines[2].y = [1.9]
  car.tick()
  assert car.report()['reason'] == 'lane_change_done'


def test_until_changed_still_ends(monkeypatch, tmp_path):
  car = Drive(monkeypatch, tmp_path)
  car.chosen = {'SignalUntilChanged'}
  car.press('left')
  start = car.now
  assert car.until_done(2000)['reason'] == 'time_over' and 85 < car.now - start < 92
  car.tick(60)
  car.press('left')
  car.sm['carControl'].latActive = False  # nobody changes lanes then: seven flashes as before
  assert car.until_done()['reason'] == 'flashes_done'
  car.tick(60)
  car.sm['carControl'].latActive = True
  car.press('right')
  car.tick(300)
  assert car.press('right')['mode'] == 'off' and car.until_done()['reason'] == 'pressed_again'


def lamp_seen(car):
  """Whether carState still tells the lane change about the lamp."""
  car.cs.leftBlinker, car.cs.rightBlinker, car.cs.blinkerLamp = True, False, 0
  car.sig.mask_car_state(car.cs, car.now)
  seen, car.cs.leftBlinker = car.cs.leftBlinker, False
  return seen


def test_an_automatic_one_flashes_three_seconds_first(monkeypatch, tmp_path):
  car = Drive(monkeypatch, tmp_path, piggyback=True)
  car.chosen = {'AutoLaneChange'}
  assert car.press('left', auto=True)['accepted']
  seen = []
  for _ in range(90):
    car.tick()
    seen.append(lamp_seen(car))
  first = seen.index(True) * .05
  assert 2.9 < first < 3.4 and all(seen[seen.index(True):])
  meta = car.sm['modelV2'].meta
  meta.laneChangeState, meta.laneChangeDirection = 'laneChangeStarting', 'left'
  car.tick(60)
  meta.laneChangeState = 'laneChangeFinishing'
  car.tick()
  assert car.report()['reason'] == 'lane_change_done' and car.report()['auto']


@pytest.mark.parametrize('cause,reason', [('wait', 'not_possible'), ('brake', 'driver_override'), ('gas', 'driver_override'), ('wheel', 'driver_override'),
                                          ('lever', 'driver_override'), ('off', 'pressed_again'), ('steering', 'not_possible')])
def test_what_ends_an_automatic_one(monkeypatch, tmp_path, cause, reason):
  car = Drive(monkeypatch, tmp_path, piggyback=True)
  car.chosen = {'AutoLaneChange'}
  car.press('left', auto=True)
  car.tick(20)
  if cause in ('brake', 'gas', 'wheel'):
    setattr(car.cs, {'brake': 'brakePressed', 'gas': 'gasPressed', 'wheel': 'steeringPressed'}[cause], True)
  elif cause == 'lever':
    car.cs.blinkerLever = 1
  elif cause == 'off':
    car.chosen.clear()
  elif cause == 'steering':
    car.sm['carControl'].latActive = False
  start = car.now
  assert car.until_done()['reason'] == reason and car.now - start < (20. if cause == 'wait' else .2)


def test_an_automatic_one_never_replaces_a_press_and_needs_its_switch(monkeypatch, tmp_path):
  car = Drive(monkeypatch, tmp_path)
  assert not car.press('left', auto=True)['accepted'] and car.sig.drive is None
  car.chosen = {'AutoLaneChange', 'SignalUntilChanged'}
  car.tick(10)
  assert car.press('right')['accepted']
  car.tick(20)
  assert not car.press('left', auto=True)['accepted'] and car.sig.drive.side == 'right' and not car.sig.drive.auto


def test_a_lane_change_keeps_it_on_and_its_end_turns_it_off(monkeypatch, tmp_path):
  car = Drive(monkeypatch, tmp_path)
  meta = car.sm['modelV2'].meta
  car.press('left')
  meta.laneChangeState, meta.laneChangeDirection = 'preLaneChange', 'left'
  car.tick(20)
  meta.laneChangeState = 'laneChangeStarting'
  car.tick(200)
  assert car.report()['flashes'] > 7 and car.report()['changing'] and not car.report()['done']
  meta.laneChangeState = 'laneChangeFinishing'
  car.tick()
  assert car.report()['reason'] == 'lane_change_done' and car.sig.session.state.startswith('restore')


@pytest.mark.parametrize('after', ['laneChangeFinishing', 'preLaneChange', 'off'])
def test_a_short_lane_change_ends_it_before_seven_flashes(monkeypatch, tmp_path, after):
  car = Drive(monkeypatch, tmp_path)
  meta = car.sm['modelV2'].meta
  car.press('right')
  meta.laneChangeState, meta.laneChangeDirection = 'laneChangeStarting', 'right'
  car.tick(40)
  meta.laneChangeState = after
  car.tick()
  assert car.report()['reason'] == 'lane_change_done' and car.report()['flashes'] < 7


def test_waiting_for_a_lane_change_does_not_keep_it_on(monkeypatch, tmp_path):
  car = Drive(monkeypatch, tmp_path)
  car.sm['modelV2'].meta.laneChangeState, car.sm['modelV2'].meta.laneChangeDirection = 'preLaneChange', 'left'
  car.press('left')
  assert car.until_done()['reason'] == 'flashes_done'


@pytest.mark.parametrize('cause,reason', [('press', 'pressed_again'), ('lever', 'driver_override'), ('hazard', 'driver_override'), ('gear', 'control_state_not_ready'),
                                          ('can', 'control_state_not_ready'), ('dark', 'lamp_feedback_missing'), ('endless', 'time_over')])
def test_what_turns_it_off_at_once(monkeypatch, tmp_path, cause, reason):
  car = Drive(monkeypatch, tmp_path)
  car.lamp = cause != 'dark'
  car.press('left')
  car.tick(30)
  if cause == 'press':
    assert car.press('right')['mode'] == 'off'
  elif cause == 'lever':
    car.cs.blinkerLever = 1
  elif cause == 'hazard':
    car.cs.leftBlinker = car.cs.rightBlinker = True
  elif cause == 'gear':
    car.cs.gearShifter = 'reverse'
  elif cause == 'can':
    car.cs.canValid = False
  elif cause == 'endless':
    car.sm['modelV2'].meta.laneChangeState, car.sm['modelV2'].meta.laneChangeDirection = 'laneChangeStarting', 'left'
  start = car.now
  assert car.until_done()['reason'] == reason
  assert car.now - start < {'dark': 3., 'endless': 31.}.get(cause, .11)
  assert car.sig.drive is None and not any(m.address == 0x16A and m.dat[16] for m in car.sent)


@pytest.mark.parametrize('cause,reason', [('blinker', 'indicator_active'), ('stock', 'indicator_active'), ('lever', 'driver_override'), ('phase', 'lamp_feedback_missing')])
def test_a_press_is_refused_when_the_lamp_is_not_free(monkeypatch, tmp_path, cause, reason):
  car = Drive(monkeypatch, tmp_path)
  if cause == 'blinker':
    car.cs.rightBlinker = True
  elif cause == 'stock':
    original = car.sig.session.observe
    monkeypatch.setattr(car.sig.session, 'observe', lambda *a: (original(*a), setattr(car.sig.session, 'stock_direction', 3)))
  elif cause == 'lever':
    car.cs.blinkerLever = 1
  else:
    car.cs.turnLampPhaseValid = False
  reply = car.press('left')
  assert not reply['accepted'] and reply['reason'] == reason and car.sig.drive is None and not car.sent


def lamps(sent):
  return {m.address: m.dat[16] if m.address == 0x16A else None for m in sent}


@pytest.mark.parametrize('side,signal', [('left', 0x60), ('right', 0x80)])
def test_piggyback_signals_without_asking_the_parking_ecu(monkeypatch, tmp_path, side, signal):
  car = Drive(monkeypatch, tmp_path, piggyback=True)
  assert car.press(side)['accepted']
  seen = []
  while not car.report().get('done'):
    seen.append(lamps(car.sent))
    car.tick()
  assert car.report()['reason'] == 'flashes_done' and car.report()['flashes'] == 7
  assert all(x == {0x165: None, 0x16A: signal} for x in seen)  # never a diagnostic message
  assert car.sent == []
  car.tick(3)
  assert car.sig.session.state == 'idle' and car.sig.session.restore_ack and car.press(side)['accepted']


@pytest.mark.parametrize('cause,reason', [('lever', 'driver_override'), ('stock', 'stock_conflict'), ('damaged', 'stock_contract'),
                                          ('parking', 'stock_conflict'), ('can', 'control_state_not_ready')])
def test_what_ends_a_piggyback_signal_at_once(monkeypatch, tmp_path, cause, reason):
  car = Drive(monkeypatch, tmp_path, piggyback=True)
  car.press('left')
  car.tick(30)
  assert car.sent
  original = car.sig.session.observe
  def observe(address, bus, data, now):
    data = bytearray(data)
    if address == 0x16A:
      if cause == 'stock':
        data = bytearray(frame(address, data[2], 'right', bus).dat)
      elif cause == 'damaged':
        data[9] ^= 1
      elif cause == 'parking':
        data[3] = 0x26
        data[:2] = checksum(address, data).to_bytes(2, 'little')
    original(address, bus, bytes(data), now)
  car.sig.session.observe = observe
  if cause == 'lever':
    car.cs.blinkerLever = 1
  elif cause == 'can':
    car.cs.canValid = False
  car.tick()
  if cause in ('stock', 'damaged', 'parking'):
    car.tick()
  assert car.sent == [] and car.report()['done'] and car.report()['reason'] == reason


def test_piggyback_stops_when_the_stock_messages_stop(monkeypatch, tmp_path):
  car = Drive(monkeypatch, tmp_path, piggyback=True)
  car.press('left')
  car.tick(10)
  monkeypatch.setattr(car.sig.session, 'observe', lambda *a: None)
  car.tick(6)
  assert car.sent == [] and car.report()['done']


def test_changing_the_send_mode_stops_until_the_next_drive(monkeypatch, tmp_path):
  car = Drive(monkeypatch, tmp_path, piggyback=True)
  car.press('left')
  car.tick(10)
  car.sig.worker.close = lambda wait: None
  car.params.value = 0
  car.tick(4)
  assert car.sent == [] and car.sig.kick_disabled
  car.params.value = 1
  car.tick(4)
  assert car.press('left')['stamp'] and car.sent == []


class RouteDrive(Drive):
  """With the signals of the route: the lamp is seen and masked as card.py does it."""
  def __init__(self, monkeypatch, tmp_path):
    super().__init__(monkeypatch, tmp_path, piggyback=True)
    self.params.get = lambda key: None
    self.sig.nav_failed = False
    self.sm['carControl'].enabled = True
    self.meta = self.sm['modelV2'].meta
    self.meta.autoTurnSignal, self.meta.autoTurnSignalLaneChange = 'none', False
    self.sig.driver_data = bytes(8)
    self.seen = []

  def drive(self, seconds):
    for _ in range(round(seconds / .05)):
      self.tick()
      assert not self.sig.nav_failed
      self.cs.leftBlinker, self.cs.rightBlinker = (self.cs.turnLampState == side for side in ('left', 'right'))
      self.sig.mask_car_state(self.cs, self.now)
      self.seen.append((self.cs.leftBlinker, self.cs.rightBlinker))
    return lamps(self.sent).get(0x16A)


def test_the_way_onto_the_main_road_is_signalled(monkeypatch, tmp_path):
  from openpilot.selfdrive.carrot.bluetooth.model import atomic_json
  car = RouteDrive(monkeypatch, tmp_path)
  for _ in range(20):
    atomic_json(tmp_path / 'merge.json', {'time': car.now, 'side': 'left'})
    sent = car.drive(.2)
  assert sent == 0x60 and car.sig.nav.showing() == 'left'
  assert car.drive(1.5) is None and not any(left or right for left, right in car.seen)
  atomic_json(tmp_path / 'merge.json', {'time': car.now, 'side': 'both'})
  assert car.drive(.3) is None


def test_a_lane_change_of_the_route_lights_the_lamp(monkeypatch, tmp_path):
  car = RouteDrive(monkeypatch, tmp_path)
  assert car.drive(1.) is None
  car.meta.autoTurnSignal, car.meta.autoTurnSignalLaneChange = 'right', True
  # The worker asks for the same, and a little longer: that must not light it up again afterwards
  hold = {'id': 'worker:1', 'direction': 'right'}
  car.sig.worker.latest = lambda: {'stamp': car.now, 'ok': True, 'hold': hold, 'events': [], 'indicator_origin': 'lane'}
  assert car.drive(3.) == 0x80 and car.sig.nav.showing() == 'right'
  request = car.sig.session.request
  assert car.drive(5.) == 0x80 and car.sig.session.request == request
  car.meta.autoTurnSignal, car.meta.autoTurnSignalLaneChange = 'none', False
  assert car.drive(.3) is None and car.sig.session.state == 'idle'
  car.sig.nav.maneuver_at = car.now
  assert car.drive(1.) is None
  assert not any(left or right for left, right in car.seen)  # never taken for the lever of the driver
