from types import SimpleNamespace as NS

import pytest

from openpilot.cereal import car, log
from openpilot.selfdrive.monitoring.sleep_warning import SleepWarning

STEP = 50_000_000
SLEEP = NS(faceOrientation=[0., 0., 0.], sleepProb=.9, phoneProb=.01)


def test_cooldown_and_limit():
  monitor = SleepWarning()
  alerts = [i for i in range(4000) if monitor.update((i+1)*STEP, False, SLEEP, True)]
  assert alerts == [200, 1400, 2600]


@pytest.mark.parametrize('change', [dict(sleepProb=.5), dict(phoneProb=.11), dict(faceOrientation=[.27, 0., 0.]),
                                    dict(faceOrientation=[]), dict(sleepProb=float('nan')), dict(faceOrientation=[0., float('nan'), 0.])])
def test_breaks_sequence(change):
  monitor = SleepWarning()
  for i in range(1, 201):
    assert not monitor.update(i*STEP, True, SLEEP, True)
  assert not monitor.update(201*STEP, True, NS(**(vars(SLEEP) | change)), True)
  assert not monitor.update(202*STEP, True, SLEEP, True)


@pytest.mark.parametrize('frame,context,valid', [(200, False, True), (199, False, True), (205, False, True),
                                                 (201, True, True), (201, False, False)])
def test_gap_duplicate_takeover_and_invalid(frame, context, valid):
  monitor = SleepWarning()
  for i in range(1, 201):
    assert not monitor.update(i*STEP, False, SLEEP, True)
  assert not monitor.update(frame*STEP, context, SLEEP, valid)


class Samples(dict):
  updated = {'driverStateV2': True}


@pytest.mark.parametrize('block', ['none', 'disabled', 'slow', 'reverse', 'missing', 'fallback', 'alert', 'stale', 'uncertain'])
def test_vision_only_without_changing_attention_or_braking(block):
  monitor = SleepWarning()
  dm = NS(wheel_on_right=False, face_detected=block != 'missing', pose=NS(low_std=block != 'uncertain'), settings=NS(_ALERT_MIN_SPEED=2.8))
  sm = Samples(carState=NS(gearShifter='reverse' if block == 'reverse' else car.CarState.GearShifter.drive,
                           vEgo=2. if block == 'slow' else 17.),
               selfdriveState=NS(enabled=False), driverStateV2=NS(leftDriverData=SLEEP))
  packet = log.Event.new_message()
  state = packet.init('driverMonitoringState')
  state.activePolicy = 'wheeltouch' if block == 'fallback' else 'vision'
  state.alertLevel = 'one' if block == 'alert' else 'none'
  for i in range(1, 202):
    sm.logMonoTime = {'driverStateV2': i*STEP}
    monitor.observe(sm, dm, state, i*.05 + (.26 if block == 'stale' else .001), block != 'disabled')
  with log.Event.from_bytes(packet.to_bytes()) as msg:
    result = msg.driverMonitoringState
    assert result.visionPolicyState.alwaysOnSleep.warning == (block == 'none')
    assert not result.lockout and not result.noResponseForceDecel and result.alertLevel == state.alertLevel
