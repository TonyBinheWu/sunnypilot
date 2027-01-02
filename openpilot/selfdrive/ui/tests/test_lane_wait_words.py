from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.ui.driving_intent import EXPIRED, HOLD_WORDS, _hold_detail, _lane, _lane_wait


def told(why, phase='preLaneChange', left=0., right=True, **more):
  meta = NS(laneChangeState=phase, laneChangeDirection='none' if phase == 'off' else 'right', laneChangeHold=why, laneChangeTrafficBlocked=False,
            indicatorPrepareSource='lane_completed', **{'laneChangeHoldSeconds': 0., 'laneChangeHoldWidth': 0., 'laneChangeWaitLeft': left, **more})
  car = NS(gearShifter='drive', steeringPressed=True, vEgo=6., leftBlinker=not right, rightBlinker=right)
  lane = _lane(meta, car, NS(latActive=True), '')
  return lane, _hold_detail(meta, lane), _lane_wait(meta, lane)


@pytest.mark.parametrize('why', [why for why in HOLD_WORDS if why != 'slow'])
def test_every_reason_has_words(why):
  assert told(why)[0] == HOLD_WORDS[why][1]


def test_numbers_and_ring():
  assert told('narrow', laneChangeHoldWidth=2.04, left=2.)[1:] == (('About {} m, 2.5 m are needed', '2.0'), [2., .5])
  assert told('narrow')[1:] == (('Waits, not changing lanes', None), None)
  assert told('recent', laneChangeHoldSeconds=1.6)[1] == ('Waits {} s more', 2)


def test_without_a_lane_change():
  assert told('expired', 'off')[:2] == (EXPIRED, ('Signal again when there is room', None))
  assert told('slow', 'off')[0] == 'Too slow to change right'
  assert told('slow', 'off', right=False)[:2] == ('Too slow to change left', ('Possible from 30 km/h', None))
  assert told('', 'off') == ('', None, None)
