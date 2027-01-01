import time
from types import SimpleNamespace as NS

import pytest

from opendbc.car.hyundai.values import HyundaiSafetyFlags
from openpilot.cereal import log
from openpilot.selfdrive.car.cluster_turn import NONE, ClusterTurn, distance, page

CP = NS(carFingerprint='KIA_EV6', passive=False, safetyConfigs=[NS(safetyParam=int(HyundaiSafetyFlags.CANFD_PARK_STEER))])


class Nav(dict):
  def __init__(self, metres=300., kind='turn', modifier='left', valid=True, **other):
    nav = log.NavInstruction.new_message(maneuverDistance=metres, maneuverType=kind, maneuverModifier=modifier, distanceRemaining=12340., timeRemaining=600.,
                                         allManeuvers=[{'distance': metres, 'type': kind, 'modifier': modifier},
                                                       {'distance': metres + 500, 'type': 'turn'}], **other)
    super().__init__(navInstruction=nav)
    self.valid, self.recv_time = {'navInstruction': valid}, {'navInstruction': 10.}


def test_as_a_built_in_navigation_sends_it():
  clock = time.mktime((2027, 1, 2, 12, 20, 0, 0, 0, -1))
  turn, distances, bar, end = page('turn', 'right', 103., 250., 12340., 600., clock)
  assert turn.hex() == '0d00000c64000000' and distances.hex() == '00006400fa00ffff' and bar.hex() == 'ffffff00ffffff1e'
  assert end.hex() == '310c1e0b0c005000'  # 12.3 km, 12:30


@pytest.mark.parametrize('kind,modifier,metres,expected', [
  ('turn', 'left', 400., '0d00002490010000'), ('turn', 'left', 640., '460000ff8002f000'), ('turn', 'left', 2340., '460000ff0200f130'),
  ('fork', 'slight right', 999., '420000ff0100f100'), ('continue', 'uturn', 80., '480000ff5000f000'), ('arrive', 'right', 60., '700000ff3c00f000'),
  ('new name', '', 50., '410000ff3200f000')])
def test_near_far_and_special_ones(kind, modifier, metres, expected):
  data = page(kind, modifier, metres)
  assert data[0].hex() == expected and data[3] == NONE[3] and data[1][1] == 0xF0 and data[1][4:] == b'\xFF' * 4
  assert (data[2][7] > 0) == (metres <= 400)


def test_distances_fit():
  for metres in (0., 4., 994.9, 995., 1049., 9_999., 6_000_000., 1e9):
    number, tenths, unit = distance(metres)
    assert 0 <= number < 65536 and 0 <= tenths < 10 and unit == (number * 10 + tenths >= 10 and metres >= 995)


def test_goes_on_between_two_words_of_navd_and_is_cleared_at_the_end():
  test, nav = ClusterTurn(CP), Nav()
  frames = test.update(nav, 20., 10.)
  assert [f.address for f in frames] == [0x4CC, 0x63E, 0x640, 0x4E8] and all(f.src == 0 and len(f.dat) == 8 for f in frames)
  assert frames[0].dat[4] | frames[0].dat[5] << 8 == 300 and test.update(nav, 20., 10.1) == []
  later = ClusterTurn(CP).update(nav, 20., 11.)[0].dat
  assert later[4] | later[5] << 8 == 280
  nav.valid['navInstruction'] = False
  cleared = [test.update(nav, 20., 10.2 + i * .1) for i in range(40)]
  assert [f.dat for f in cleared[0]] == list(NONE) and 3 <= sum(map(bool, cleared)) <= 6 and cleared[-1] == []


def test_nothing_without_a_route_when_it_is_old_or_in_another_car():
  assert ClusterTurn(CP).update(Nav(valid=False), 0., 10.) == [] and ClusterTurn(CP).update(Nav(kind=''), 0., 10.) == []
  assert ClusterTurn(CP).update(Nav(), 0., 13.5) == [] and ClusterTurn(CP).update(Nav(metres=float('nan')), 0., 10.) == []
  for other in ({'carFingerprint': 'KIA_SORENTO_2024'}, {'passive': True}, {'safetyConfigs': [NS(safetyParam=0)]}):
    assert ClusterTurn(NS(**{**vars(CP), **other})).update(Nav(), 0., 10.) == []


def test_an_error_stays_here():
  test = ClusterTurn(CP)
  assert test.update({}, 0., 10.) == [] and not test.enabled
