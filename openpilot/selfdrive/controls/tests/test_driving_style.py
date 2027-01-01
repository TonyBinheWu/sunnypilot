from types import SimpleNamespace as NS

import pytest

from openpilot.cereal import log
from openpilot.selfdrive.controls.lib.driving_style import FOLLOW, DrivingStyle, Gap
from openpilot.selfdrive.controls.lib.upstream_mpc.long_mpc import get_T_FOLLOW
from openpilot.selfdrive.controls.tests.test_formosa10 import scenario
from openpilot.selfdrive.controls.tests.test_sunny_cruise_planner import advance

LEVELS = (Gap.moreRelaxed, Gap.relaxed, Gap.standard, Gap.aggressive)


def style(on):
  switch = NS(on=on)
  return DrivingStyle(NS(get_bool=lambda key: key == 'DrivingStyles' and switch.on), .05), switch


def test_without_styles_every_level_is_as_before():
  s, _ = style(False)
  for plain in (1.45, 1.25, 1.75, 1.45):
    assert s.follow(Gap.moreRelaxed, plain) == plain


def test_four_styles_and_none_closer_than_before():
  values = [style(True)[0].follow(level, 1.45) for level in LEVELS]
  assert values == [2., 1.7, 1.45, 1.25]
  assert min(FOLLOW.values()) == get_T_FOLLOW(log.LongitudinalPersonality.aggressive)
  assert FOLLOW[Gap.standard] == get_T_FOLLOW(log.LongitudinalPersonality.standard)


def test_another_style_changes_the_gap_gently_and_switching_off_too():
  s, switch = style(True)
  assert s.follow(Gap.standard, 1.45) == 1.45
  values = [s.follow(Gap.moreRelaxed, 1.45) for _ in range(100)]
  steps = [b - a for a, b in zip([1.45, *values], values, strict=False)]
  assert max(steps) <= .15 * .05 + 1e-9 and values[-1] == pytest.approx(2.)
  switch.on = False
  values = [s.follow(Gap.moreRelaxed, 1.45) for _ in range(120)]
  assert values[0] > 1.9 and values[-1] == 1.45 and s.follow(Gap.aggressive, 1.25) == 1.25


@pytest.mark.parametrize('level', LEVELS)
def test_the_planner_plans_with_it(monkeypatch, level):
  found = {}
  for on in (False, True):
    planner, sm = scenario(monkeypatch)
    planner.style = style(on)[0]
    sm['selfdriveState'].personality = NS(raw=level)
    lead = sm['radarState'].leadOne
    lead.status, lead.dRel, lead.vLead, lead.modelProb = True, 45., 25., 1.
    for _ in range(30):
      advance(sm)
      planner.update(sm)
    found[on] = planner.t_follow, planner.mpc.params[0, 4]
  assert found[True] == pytest.approx((FOLLOW[level],) * 2)
  assert found[False] == pytest.approx((1.25 if level == Gap.aggressive else 1.45,) * 2)
