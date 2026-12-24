import os
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from turn_check import away, drives, find_logs, judge, turns


def turn(model=150.0, limited=None, follow=1.0, late=0.3, torque=0.6, active=True, hands=0, sign=1):
  t = np.arange(0, 8, 0.04)

  def shape(x):
    return np.clip(np.minimum((x - 1) / 2, (7 - x) / 2), 0, 1)
  limited = model if limited is None else limited
  one = np.ones_like(t)
  return np.column_stack([t, 5 * one, sign * follow * limited * shape(t - late), sign * model * shape(t), sign * limited * shape(t),
                          sign * torque * shape(t), active * one, (abs(hands) > 350) * one, one, sign * hands * one])


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize("change,verdict", [
  ({}, "有跟上"), ({"follow": 0.7}, "沒跟上"), ({"torque": 1.0}, "到頂"), ({"limited": 100.0}, "被安全限制"),
  ({"active": False}, "沒有在轉"), ({"hands": 400}, "幫忙"), ({"hands": -400}, "反方向")])
def test_verdicts(change, verdict, sign):
  rows = turn(sign=sign, **change)
  assert len(turns(rows)) == 1
  _, verdicts = judge(rows)
  assert len(verdicts) == 1 and verdict in verdicts[0]


def test_straight_is_no_turn():
  assert turns(turn(model=10.0)) == []


def test_finds_logs_by_their_own_time(tmp_path):
  start = 1766485800  # 18:30 in Taiwan
  for i, minutes in enumerate((0, 1, 2, 30)):
    (tmp_path / f"r--{i}").mkdir()
    log = tmp_path / f"r--{i}" / "rlog.zst"
    log.write_bytes(b"")
    os.utime(log, (start + 60 * minutes,) * 2)  # the folders have the time of now
  (tmp_path / "boot").mkdir()
  logs = find_logs(tmp_path)
  assert [away(t, 18 * 60 + 31) for t, _ in logs] == pytest.approx([1, 0, 1, 29])
  assert [line.split()[-2:] for line in drives(logs)] == [["3", "段"], ["1", "段"]]
  assert away(start, 5) == pytest.approx(335)
