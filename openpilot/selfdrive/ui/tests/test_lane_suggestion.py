from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.ui import lane_suggestion as module
from openpilot.selfdrive.ui.lane_suggestion import LaneSuggester, SlotView, room, senses_rear, suggestion_text

XS = np.linspace(0, 100, 33)
FAULTS = dict.fromkeys(('canError', 'wrongConfig', 'radarFault', 'radarUnavailableTemporary'), False)


def lead(d=None, v=0., y=0., a=0.):
  return NS(status=d is not None, dRel=d or 0., vLead=v, yRel=-y, aLeadK=a)


class Road(dict):
  """26 m/s behind a vehicle with 25 m/s, the driver has set 115 km/h."""
  def __init__(self, others=(), **more):
    line = lambda y: NS(x=XS, y=np.full(33, y))  # noqa: E731
    self.now, self.others, self.behind = 100., others, []
    super().__init__(
      carState=NS(vEgo=26., vCruise=115., canValid=True, canTimeout=False, gearShifter='drive', steeringAngleDeg=0., leftBlinker=False, rightBlinker=False,
                  leftBlindspot=False, rightBlindspot=False, leftLaneLine=10, rightLaneLine=10),
      carControl=NS(latActive=True, longActive=True), longitudinalPlan=NS(trafficState=0),
      modelV2=NS(laneLines=[line(y) for y in (-5.1, -1.7, 1.7, 5.1)], laneLineProbs=[.9] * 4, leadsV3=[],
                 meta=NS(laneChangeState='off', laneChangeDirection='none', laneChangeAvailableLeft=True, laneChangeAvailableRight=True,
                         laneChangeTrafficBlocked=False)),
      radarState=NS(leadOne=lead(40., 25.), leadTwo=lead(), leadLeft=lead(), leadRight=lead(), leadsLeft=[], leadsCenter=[], leadsRight=[]))
    for key, value in more.items():
      service, _, name = key.partition('__')
      setattr(self[service] if service != 'meta' else self['modelV2'].meta, name, value)
    self.valid = self.seen = dict.fromkeys((*self, 'liveTracks'), True)

  def drive(self, seconds, suggester=None, **more):
    suggester, seen = suggester or LaneSuggester(), []
    for _ in range(round(seconds * 10)):
      self.now += .1
      self['liveTracks'] = NS(errors=NS(**FAULTS), hasDisplayData=False, behind=self.behind, points=[
        NS(measured=True, radarSource='corner430', trackId=i, dRel=d, yRel=-y, vLead=v) for i, (d, y, v) in enumerate(self.others)])
      self.logMonoTime = dict.fromkeys(self, int(self.now * 1e9))
      seen.append(suggester.update(self, self.now, **{'rear_sensed': True, **more}))
    return seen


def test_a_slow_vehicle_ahead_and_room_beside_is_offered_after_a_while():
  seen = Road().drive(10)
  assert not any(seen[:28]) and seen[-1]['side'] == 'left' and seen[-1]['phase'] == 'offer'
  assert seen[-1]['right'] == pytest.approx(-3.4) and len(seen[-1]['lane']) == 8 and all(-5.2 < v < -1.6 for row in seen[-1]['lane'] for v in row[1:])
  assert suggestion_text(seen[-1]) == ('Room on the left', 'Check, then signal left') and suggestion_text(None) is None


@pytest.mark.parametrize('more', [
  {'radarState__leadOne': lead(40., 31.)}, {'radarState__leadOne': lead()}, {'radarState__leadOne': lead(90., 25.)},  # no need
  {'radarState__leadOne': lead(40., 25., a=-1.5)}, {'longitudinalPlan__trafficState': 1},                             # it stops for something
  {'carState__vEgo': 9.}, {'carState__steeringAngleDeg': 40.}, {'carState__canValid': False}, {'carControl__latActive': False},
  {'carControl__longActive': False}, {'modelV2__laneLineProbs': [.9, .2, .2, .9]},
])
def test_nothing_is_offered(more):
  assert not any(Road(**more).drive(8))


def test_not_without_eyes_behind_before_a_turn_or_when_it_is_off():
  assert not any(Road().drive(8, rear_sensed=False)) and not any(Road().drive(8, turn_near=True)) and not any(Road().drive(8, enabled=False))
  assert senses_rear(NS(enableBsm=True)) and not senses_rear(NS(enableBsm=False)) and not senses_rear(None)


@pytest.mark.parametrize('left', [
  {'others': [(-4., -3.4, 26.)]}, {'others': [(3., -3.4, 26.)]},      # beside us
  {'others': [(-25., -3.4, 34.)]},                                    # comes fast from behind
  {'others': [(35., -3.4, 24.)]},                                     # as slow as our lead
  {'carState__leftBlindspot': True}, {'meta__laneChangeAvailableLeft': False}, {'carState__leftLaneLine': 11}, {'carState__leftLaneLine': 20},
])
def test_the_other_side_is_offered_when_the_left_is_taken(left):
  road = Road(**left)
  assert {row['side'] for row in road.drive(8) if row} == {'right'}
  road = Road(**{**left, 'meta__laneChangeAvailableRight': False})
  assert not any(road.drive(8))


def test_somebody_in_the_place_takes_it_away_at_once_and_it_is_not_repeated_all_the_time():
  road, suggester = Road(meta__laneChangeAvailableRight=False), LaneSuggester()
  assert road.drive(6, suggester)[-1]
  road.others = [(-3., -3.4, 27.)]
  assert not any(road.drive(1, suggester))
  road.others = ()
  assert not any(road.drive(5, suggester)) and road.drive(8, suggester)[-1]
  assert not any(road.drive(module.SHOWN_FOR + 8, suggester)[-60:])  # not taken: quiet for a while


def test_the_driver_signals():
  road, suggester = Road(), LaneSuggester()
  road.drive(6, suggester)
  road['carState'].leftBlinker = True
  seen = road.drive(1, suggester)
  assert all(row['phase'] == 'go' and row['side'] == 'left' for row in seen) and suggestion_text(seen[-1]) is None
  road.others = [(-3., -3.4, 27.)]
  assert road.drive(1, suggester)[-1]['phase'] == 'wait'
  road['modelV2'].meta.laneChangeState, road.others = 'laneChangeStarting', ()
  assert not any(road.drive(2, suggester))
  road['modelV2'].meta.laneChangeState, road['carState'].leftBlinker = 'off', False
  assert not any(road.drive(6, suggester))


def test_the_place_lies_between_the_others():
  place = lambda d: (-1.7, -5.1)  # noqa: E731
  assert room(place, [], 25., None) == 0.
  assert -9. < room(place, [(-22., -3.4, 25.), (14., -3.4, 25.)], 25., None) <= 0.
  assert room(place, [(-22., -3.4, None)], 25., None) is None and room(place, [(-30., -3.4, None)], 25., None) == 0.
  assert room(place, [(0., 3.4, 25.), (0., -8., 25.)], 25., None) == 0.  # other lanes


def test_the_drawn_place_fades_and_glides():
  view, a = SlotView(), {'side': 'left', 'phase': 'offer', 'ahead': 0., 'right': -3.4, 'heading': 0., 'lane': []}
  for _ in range(10):
    view.update(a, .05)
  assert view.level == 1. and 0. < view.update({**a, 'ahead': 5.}, .05)['ahead'] < 2.
  assert view.update({**a, 'side': 'right'}, .05)['side'] == 'left'
  for _ in range(20):
    view.update({**a, 'side': 'right'}, .05)
  assert view.value['side'] == 'right'
  for _ in range(10):
    view.update(None, .05)
  assert view.value is None
