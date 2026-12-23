"""The EV6 angle servo's learning, against a simulated steering whose true values are known."""
import json
import math
from types import SimpleNamespace

import numpy as np
import pytest

from openpilot.selfdrive.controls import ev6_servo_learner as learner
from openpilot.selfdrive.controls.lib import ev6_angle_servo as servo
from openpilot.selfdrive.controls.lib import ev6_servo_learning as learning


def drive(speed, stiffness=1.0, friction=1.0, delay=10, seconds=60, seed=0, table=None, amplitude=12.0, push=0.0):
  """One minute of curves with the servo steering a plant that differs from its tables. Same columns as the learner reads."""
  rng = np.random.default_rng(seed)
  s, angle, rate, torques, rows, history = servo.AngleServo(stiffness=table), 0.0, 0.0, [0.0] * (delay + 1), [], []
  k, c, f = (float(np.interp(speed, servo.SPEEDS, t)) * x for t, x in ((servo.STIFFNESS, stiffness), (servo.VISCOUS, 1.0), (servo.FRICTION, friction)))
  phase, noise = rng.uniform(0, 6.28, 3), 0.0
  for i in range(seconds * 100):
    t = i / 100
    target = amplitude * (math.sin(0.35 * t + phase[0]) + 0.5 * math.sin(0.9 * t + phase[1])) / 1.2 * min(1, t / 3)
    history.append(target)
    s.feed(target)
    torque, _ = s.update(round(angle, 1), speed, 0.0, 31, False)
    step = 10 / 384 if speed < 11 else 2 / 330
    torques.append(float(np.clip(torque, torques[-1] - step, torques[-1] + step)))
    noise += (rng.normal() * 0.02 - noise) * 0.02
    for _ in range(4):
      drag = f * math.tanh(rate / 1.5) / rate if abs(rate) > 1e-6 else f / 1.5
      rate = (rate + 0.0025 * (torques[-1 - delay] - k * angle + push + noise) / 0.0006) / (1 + 0.0025 * (c + drag) / 0.0006)
      angle += 0.0025 * rate
    rows.append((speed, angle, torques[-1], 0.0, 0.0, history[max(0, i - 31)]))
  return np.array(rows)


def learn(band, minutes, state=None, **plant):
  state = state or learning.new_state()
  speed = 0.5 * (learning.BANDS[band].low + learning.BANDS[band].high)
  for _ in range(minutes):
    state["seed"] = state.get("seed", 0) + 1
    learning.add_minute(state, [drive(speed, seed=state["seed"], **plant)], 1)
  return state


@pytest.mark.parametrize("band", [0, 1, 2])
@pytest.mark.parametrize("truth", [0.8, 1.0, 1.2])
def test_finds_the_true_stiffness(band, truth):
  for plant in ({}, {"friction": 1.3}, {"delay": 14}, {"push": 0.02}):
    scale, problem = learning.estimate(learn(band, 5, stiffness=truth, **plant)["bands"][band]["chunks"])
    assert problem is None
    assert abs(scale - truth) < 0.12, plant


def test_takes_over_the_learned_value_at_once():
  state = learn(1, 5, stiffness=1.18)
  assert learning.step(state)
  assert abs(state["bands"][1]["scale"] - 1.18) < 0.08
  assert [state["bands"][i]["scale"] for i in (0, 2)] == [1.0, 1.0]
  assert not learning.step(state)  # nothing new, nothing changes


def test_stops_at_the_limit():
  for truth, end in ((1.6, 1 + learning.LIMIT), (0.5, 1 - learning.LIMIT)):
    state = learn(1, 6, stiffness=truth)
    learning.step(state)
    assert state["bands"][1]["scale"] == pytest.approx(end)
    assert "到上限" in learning.status(state)


def test_settles():
  """One more drive after another in an unchanged car hardly moves the result."""
  state, seen = learn(1, 6, stiffness=1.15), []
  for _ in range(8):
    learn(1, 2, state, stiffness=1.15)
    learning.step(state)
    seen.append(state["bands"][1]["scale"])
  assert max(seen) - min(seen) < 0.05


def test_too_little_or_straight_driving_changes_nothing():
  state = learn(1, 1, stiffness=1.2)
  assert not learning.step(state) and state["bands"][1]["scale"] == 1.0
  state = learn(1, 10, stiffness=1.2, amplitude=1.5)
  assert not learning.step(state) and state["bands"][1]["scale"] == 1.0


def test_contradicting_data_changes_nothing():
  chunks = [learn(1, 1, stiffness=truth)["bands"][1]["chunks"][0] | {"seconds": seconds}
            for truth, seconds in ((0.6, 50.0), (1.6, 49.0), (1.6, 48.0), (0.6, 47.0), (0.6, 46.0), (1.6, 45.0))]
  state = learning.new_state()
  state["bands"][1] = {"chunks": chunks, "scale": 1.0, "new": True}
  assert learning.estimate(chunks)[1] is not None
  assert not learning.step(state) and state["bands"][1]["scale"] == 1.0


def test_follows_a_change_of_the_car():
  state = learn(1, 6, stiffness=1.2)
  learning.step(state)
  assert state["bands"][1]["scale"] > 1.1
  for _ in range(10):
    learn(1, 1, state, stiffness=0.9)
    learning.step(state)
  assert state["bands"][1]["scale"] < 1.0


def test_learned_table_steers_better():
  for speed, truth in ((8.0, 1.25), (14.0, 0.75), (21.0, 1.25)):
    table = [k * truth for k in servo.STIFFNESS]
    error = [np.sqrt(np.mean((s[500:, 5] - s[500:, 1]) ** 2)) for s in (drive(speed, truth), drive(speed, truth, table=table))]
    assert error[1] < error[0]


def test_extremes_of_the_learned_range_stay_steady():
  for scale in (1 - learning.LIMIT, 1 + learning.LIMIT):
    table = [k * scale for k in servo.STIFFNESS]
    for speed in (5.0, 9.5, 14.0, 18.5, 23.3):
      for plant in ({}, {"stiffness": 1.3}, {"stiffness": 0.7}, {"delay": 16, "friction": 0.6}):
        s = drive(speed, table=table, seconds=25, amplitude=0.0, push=0.05, **plant)
        assert np.ptp(s[-600:, 1]) < 0.5, (scale, speed, plant)


class Params:
  def __init__(self, value, **others):
    self.values = {learning.PARAM: value, learning.SCALE_PARAM: False, learning.CUSTOM_LIMIT_PARAM: 0} | others

  def get(self, key):
    return self.values[key]


def test_only_sound_files_are_used(tmp_path, monkeypatch):
  path, live = str(tmp_path / "state.json"), str(tmp_path / "live.json")
  state = learning.new_state()
  state["bands"][1]["scale"] = 1.1
  (tmp_path / "state.json").write_text(json.dumps(state))
  table = learning.LiveStiffness(path, live).table
  assert table[3] == pytest.approx(servo.STIFFNESS[3] * 1.1) and table[0] == servo.STIFFNESS[0] and table[-2:] == servo.STIFFNESS[-2:]
  for mode in (None, learning.OFF, learning.LEARN_ONLY):
    assert learning.live_stiffness(Params(mode)) is None
  assert learning.live_stiffness(Params(learning.APPLY), state_path=path, live_path=live).table == table

  broken = []
  for value in (3.0, float("nan"), "1.1", None):
    state["bands"][1]["scale"] = value
    broken.append(json.dumps(state))
  for text in (*broken, "", "{", "[]", "null", "{}"):
    (tmp_path / "state.json").write_text(text)
    assert learning.LiveStiffness(path, live).table == servo.STIFFNESS, text
  state["bands"][1]["scale"] = 1.1
  (tmp_path / "state.json").write_text(json.dumps(state))
  with monkeypatch.context() as other:  # learned for other tables
    other.setattr(servo, "FRICTION", [0.0] * len(servo.FRICTION))
    assert learning.LiveStiffness(path, live).table == servo.STIFFNESS

  for text in ("", "null", "[]", '{"scales": [1]}', learning.live_text(state).replace("1.1", "9.0"), learning.live_text(state).replace("1.1", "NaN")):
    (tmp_path / "live.json").write_text(text)
    assert learning.read_scales(live) is None, text


def test_fades_in_while_driving(tmp_path):
  path, live = str(tmp_path / "state.json"), str(tmp_path / "live.json")
  follow = learning.LiveStiffness(path, live)
  for _ in range(500):
    assert follow.update() == servo.STIFFNESS
  state = learning.new_state()
  state["bands"][0]["scale"] = 1.12
  learner.write(live, learning.live_text(state))
  seen = [follow.update()[0] / servo.STIFFNESS[0] for _ in range(1600)]
  assert max(np.diff([1.0, *seen])) <= learning.FADE + 1e-9
  assert seen[600] < 1.08 and seen[-1] == pytest.approx(1.12)
  learner.write(live, "nonsense")
  assert [follow.update() for _ in range(300)][-1][0] == pytest.approx(1.12 * servo.STIFFNESS[0])


def test_learns_and_applies_within_one_drive(tmp_path):
  """Messages in, table out: a car that needs 20 % more is steered with about that after a few minutes."""
  path, live, status = str(tmp_path / "state.json"), str(tmp_path / "live.json"), []
  L, follow = learner.Learner(1, status.append, path, live), learning.LiveStiffness(path, live)
  history = []
  for minute in range(4):
    rows = drive(14.0, 1.2, seed=minute + 40, table=follow.table)
    history.append(follow.table[3] / servo.STIFFNESS[3])
    for i, (v, angle, torque, driver, roll, _) in enumerate(rows):
      t = int((minute * 60 + i / 100 + 1) * 1e9)
      L.feed([message(t, "controlsState", desiredCurvature=0.0, curvature=0.0),
              message(t - 4, "carState", vEgo=v, steeringAngleDeg=angle + 0.5, steeringTorque=driver, steeringPressed=False, steerFaultTemporary=False),
              message(t - 3, "carOutput", actuatorsOutput=SimpleNamespace(torque=torque)),
              message(t - 2, "carControl", latActive=True), message(t - 1, "liveParameters", angleOffsetDeg=0.5, roll=roll)])
      follow.update()
  for _ in range(2500):
    follow.update()
  assert history[0] == 1.0
  assert abs(follow.table[3] / servo.STIFFNESS[3] - 1.2) < 0.08
  assert "中速 +" in status[-1]
  assert learning.LiveStiffness(path, live).table[3] == pytest.approx(L.state["bands"][1]["scale"] * servo.STIFFNESS[3])  # kept for the next drive


def message(t, kind, **fields):
  return SimpleNamespace(which=lambda: kind, logMonoTime=t, **{kind: SimpleNamespace(**fields)})


def test_driver_steering_is_not_learned_from():
  c = learner.Collector()
  for i in range(1000):
    c.feed(message(i * 10_000_000, "carState", vEgo=14.0, steeringAngleDeg=10.0, steeringTorque=300, steeringPressed=True, steerFaultTemporary=False))
    c.feed(message(i * 10_000_000, "carControl", latActive=True))
    c.feed(message(i * 10_000_000, "liveParameters", angleOffsetDeg=0.0, roll=0.0))
    c.feed(message(i * 10_000_000 + 1, "controlsState", desiredCurvature=0.0, curvature=0.0))
  assert c.seconds() > 9 and c.take() == [] and c.rows == []


def test_start_over(tmp_path):
  path, live, seen = str(tmp_path / "state.json"), str(tmp_path / "live.json"), {}
  params = SimpleNamespace(put=lambda k, v: seen.update({k: v}), put_bool=lambda k, v: seen.update({k: v}))
  learner.start_over(params, path, live)  # nothing there yet
  state = learning.new_state()
  state["bands"][1]["scale"] = 1.1
  learner.write(path, json.dumps(state))
  learner.write(live, learning.live_text(state))
  follow = learning.LiveStiffness(path, live)
  learner.start_over(params, path, live)
  assert learning.LiveStiffness(path, live).table == servo.STIFFNESS
  assert learning.load_state(path + ".old") == state
  assert seen[learning.RESET_PARAM] is False and "已清除" in seen[learning.STATUS_PARAM]
  assert follow.table[3] > servo.STIFFNESS[3]
  for _ in range(2000):
    follow.update()
  assert follow.table == pytest.approx(servo.STIFFNESS)


def test_data_is_limited_and_empty_input_is_fine():
  state = learn(1, 14, stiffness=1.0)
  assert sum(c["seconds"] for c in state["bands"][1]["chunks"]) < learning.KEEP_SECONDS + 60
  for odd in ([], [np.zeros((10, 6))], [np.full((500, 6), np.nan)]):
    learning.add_minute(state, odd, None)
  assert learning.valid(state)


def test_scales_of_another_torque_limit_are_not_used(tmp_path):
  assert learning.state_file(Params(2)) == learning.STATE_FILE
  assert learning.state_file(Params(2, KiaTaco2Torque=True)) != learning.STATE_FILE
  assert learning.live_stiffness(Params(learning.APPLY, CustomSteerMax=300)) is None

  seen, usable = [], [False]
  L = learner.Learner(1, seen.append, str(tmp_path / "state.json"), str(tmp_path / "live.json"), usable=lambda: usable[0])
  L.collector.take = lambda: [drive(14.0, 1.2)]
  assert not L.minute() and "暫停" in seen[-1] and not (tmp_path / "state.json").exists()
  usable[0] = True
  L.minute()
  assert (tmp_path / "state.json").exists()
