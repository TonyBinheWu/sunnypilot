"""What the angle servo learns from its own drives: how much torque holds the steering in a curve, per speed range.

Only the stiffness table is scaled. It is feedforward, so a wrong value costs accuracy in curves and is corrected by the
feedback, but it cannot make the servo loop unstable. The change is limited to a quarter and fades in at 1 % per second.

Straight driving says nothing about stiffness, so only time in curves counts. On highways the wheel turns by about a
degree, too little to learn from, so nothing is learned above 88 km/h.

Every chunk of driving is kept as the sums a least squares fit needs. Old chunks are dropped, which lets the result
follow other tires, tire pressure or seasons.
"""
import json
import math
import os
from typing import NamedTuple

import numpy as np

from openpilot.selfdrive.controls.lib import ev6_angle_servo as servo

PARAM, STATUS_PARAM, RESET_PARAM = "Ev6ServoLearning", "Ev6ServoLearningStatus", "Ev6ServoLearningReset"
OFF, LEARN_ONLY, APPLY = 0, 1, 2
STATE_FILE = "/data/ev6_servo_learning.json"
LIVE_FILE = "/dev/shm/ev6_servo_scales.json"   # only the scales, for the controller while driving
VERSION = 2
# Torque is a share of the controller's CAN limit. This param changes that limit, so what was learned with it is kept apart.
SCALE_PARAM, CUSTOM_LIMIT_PARAM = "KiaTaco2Torque", "CustomSteerMax"


class Band(NamedTuple):
  name: str
  low: float         # m/s
  high: float
  min_angle: float   # degrees, less is not a curve
  nodes: tuple       # entries of the servo's tables that this range scales


BANDS = (Band("低", 3.5, 11.0, 3.0, (0, 1, 2)), Band("中", 11.0, 17.0, 3.0, (3, 4)), Band("高", 17.0, 24.5, 3.0, (5, 6, 7)))

DELAY = 12                    # frames from torque to angle
MAX_ANGLE = 90.0
SMOOTH = 31                   # frames
NEED_SECONDS = 40.0           # of curves in a range before anything is applied
NEED_CHUNKS = 3               # from different minutes
KEEP_SECONDS = 300.0          # of curves, the newest
MAX_CHUNKS = 150
MAX_SPREAD = 0.15             # both halves of the data have to agree this well
LIMIT = 0.25                  # largest change of the table
FADE = 0.01                   # per second

# Unknowns: scale of stiffness, friction and viscous table, scale of roll, torque per driver torque, offset
PRIOR = np.array([1.0, 1.0, 1.0, 1.0, -0.1, 0.0])
PRIOR_SD = np.array([0.2, 0.1, 0.15, 0.25, 0.1, 0.03])
NOISE = 0.045 ** 2 * 60       # variance of one frame times the frames that share an error
SIZE = len(PRIOR)


def usable(params):
  """With a limit set by hand the learned scales would belong to no known torque."""
  return not params.get(CUSTOM_LIMIT_PARAM)


def state_file(params, name="", bands=None):
  """name: of the car, see hkg_servo.name. bands: whether the speed bands set its torque scale, None: the classic CAN switch"""
  path = STATE_FILE.replace(".json", f"_{name}.json") if name else STATE_FILE
  return path.replace(".json", "_taco2.json") if (params.get(SCALE_PARAM) if bands is None else bands) else path


def _filters(window=SMOOTH, order=3, dt=0.01):
  half = window // 2
  fit = np.linalg.pinv(np.vander(np.arange(-half, half + 1) * dt, order + 1, increasing=True))
  return fit[0][::-1], fit[1][::-1]


FILTERS = _filters()


def smooth(x, derivative=0):
  return np.convolve(np.pad(x, SMOOTH // 2, mode="edge"), FILTERS[derivative], mode="valid")


def signature(tables=servo.EV6_TABLES):
  """Learned scales belong to these tables only."""
  if tables is servo.EV6_TABLES:
    return [VERSION, servo.SPEEDS, servo.STIFFNESS, servo.VISCOUS, servo.FRICTION, servo.ROLL]
  return [VERSION, servo.SPEEDS] + [[round(float(v), 6) for v in row] for row in tables[:4]]


def chunk(pieces, band, tables=servo.EV6_TABLES):
  """Sums of one minute. pieces: arrays with columns v, angle, torque, driver torque, roll, wanted angle on a 100 Hz grid."""
  a, b, yy, frames = np.zeros((SIZE, SIZE)), np.zeros(SIZE), 0.0, 0
  miss, miss_frames = 0.0, 0
  for s in pieces:
    if len(s) < SMOOTH + DELAY:
      continue
    v, angle, rate, torque = s[:, 0], smooth(s[:, 1]), smooth(s[:, 1], 1), smooth(s[:, 2])

    def table(values, v=v):
      return np.interp(v, servo.SPEEDS, values)

    x = np.column_stack([table(tables.stiffness) * angle, table(tables.friction) * np.tanh(rate / 1.5), table(tables.viscous) * rate,
                         table(tables.roll) * s[:, 4], smooth(s[:, 3]) / 100, np.ones(len(s))])
    use = (v >= band.low) & (v < band.high) & (np.abs(angle) > band.min_angle) & (np.abs(angle) < MAX_ANGLE)
    miss += float(((s[:, 5] - s[:, 1])[use] ** 2).sum())
    miss_frames += int(use.sum())
    x, y = x[DELAY:][use[DELAY:]], torque[:-DELAY][use[DELAY:]]
    a, b, yy, frames = a + x.T @ x, b + x.T @ y, yy + float(y @ y), frames + len(y)
  if frames < 50 or not (np.isfinite(a).all() and np.isfinite(b).all()):
    return None
  return {"a": a.tolist(), "b": b.tolist(), "yy": yy, "seconds": frames / 100, "miss": math.sqrt(miss / miss_frames)}


def add(chunks):
  return sum(np.array(c["a"]) for c in chunks), sum(np.array(c["b"]) for c in chunks), sum(c["yy"] for c in chunks)


def solve(chunks, stiffness=None):
  """Fit of the unknowns, the stiffness scale optionally held."""
  a, b, _ = add(chunks)
  precision = 1 / PRIOR_SD ** 2
  if stiffness is not None:
    precision = precision.copy()
    precision[0] = 1e9
  prior = PRIOR if stiffness is None else np.r_[stiffness, PRIOR[1:]]
  return np.linalg.solve(a / NOISE + np.diag(precision), b / NOISE + precision * prior)


def leftover(chunks, w):
  a, b, yy = add(chunks)
  return float(w @ a @ w - 2 * b @ w + yy)


def estimate(chunks):
  """(scale, reason why it cannot be used or None)"""
  if not chunks:
    return 1.0, "沒有資料"
  scale = float(solve(chunks)[0])
  if sum(c["seconds"] for c in chunks) < NEED_SECONDS or len(chunks) < NEED_CHUNKS:
    return scale, "累積中"
  # halves with about equal time in curves
  halves, seconds = ([], []), [0.0, 0.0]
  for c in sorted(chunks, key=lambda c: -c["seconds"]):
    i = int(seconds[1] < seconds[0])
    halves[i].append(c)
    seconds[i] += c["seconds"]
  fits = [solve(h) for h in halves]
  if abs(fits[0][0] - fits[1][0]) > MAX_SPREAD:
    return scale, "結果不一致"
  # the scale from one half has to explain the other half better than the original table
  learned = leftover(halves[1], fits[0]) + leftover(halves[0], fits[1])
  original = leftover(halves[1], solve(halves[0], 1.0)) + leftover(halves[0], solve(halves[1], 1.0))
  if learned >= original:
    return 1.0, None  # the original is as good, go back to it
  return scale, None


def new_state(tables=servo.EV6_TABLES):
  return {"signature": signature(tables), "bands": [{"chunks": [], "scale": 1.0} for _ in BANDS]}


def valid(state, tables=servo.EV6_TABLES):
  try:
    return (state["signature"] == signature(tables) and len(state["bands"]) == len(BANDS) and
            all(isinstance(b["scale"], float) and abs(b["scale"] - 1) <= LIMIT + 1e-9 for b in state["bands"]))
  except (KeyError, TypeError):
    return False


def load_state(path=None, tables=servo.EV6_TABLES):
  try:
    with open(path or STATE_FILE) as f:
      state = json.load(f)
    if valid(state, tables):
      return state
  except (OSError, ValueError):
    pass
  return new_state(tables)


def add_minute(state, pieces, mode, tables=servo.EV6_TABLES):
  """Take in about a minute of driving. mode: the servo setting it was driven with. True if there was a curve in it."""
  for band, store in zip(BANDS, state["bands"], strict=True):
    c = chunk(pieces, band, tables)
    if c is not None:
      store["chunks"].append(c | {"mode": mode})
      while len(store["chunks"]) > MAX_CHUNKS or sum(x["seconds"] for x in store["chunks"][1:]) > KEEP_SECONDS:
        store["chunks"].pop(0)
      store["new"] = True
  return any(store.get("new", False) for store in state["bands"])


def step(state):
  """With new data: each range takes over what its data says, if the data is good enough."""
  changed = False
  for store in state["bands"]:
    if not store.pop("new", False):
      continue
    scale, problem = estimate(store["chunks"])
    if problem is not None:
      continue
    scale = float(min(max(scale, 1 - LIMIT), 1 + LIMIT))
    changed |= scale != store["scale"]
    store["scale"] = scale
  return changed


def node_scales(state):
  scales = [1.0] * len(servo.SPEEDS)
  for band, store in zip(BANDS, state["bands"], strict=True):
    for node in band.nodes:
      scales[node] = store["scale"]
  return scales


def status(state):
  """Short line for the phone."""
  parts = []
  for band, store in zip(BANDS, state["bands"], strict=True):
    seconds = sum(c["seconds"] for c in store["chunks"])
    _, problem = estimate(store["chunks"])
    note = f"彎道 {seconds:.0f}/{NEED_SECONDS:.0f} 秒" if seconds < NEED_SECONDS else problem or f"{100 * (store['scale'] - 1):+.0f}%"
    if abs(store["scale"] - 1) > LIMIT - 1e-6:
      note += " (到上限)"
    parts.append(f"{band.name}速 {note}")
  return " | ".join(parts)


def live_text(state, tables=servo.EV6_TABLES):
  return json.dumps({"signature": signature(tables), "scales": node_scales(state)})


def read_scales(path, tables=servo.EV6_TABLES):
  """Scales from LIVE_FILE, None if there is anything odd about it."""
  try:
    with open(path) as f:
      data = json.load(f)
    scales = data["scales"]
    if data["signature"] == signature(tables) and len(scales) == len(servo.SPEEDS) and all(abs(float(s) - 1) <= LIMIT + 1e-9 for s in scales):
      return [float(s) for s in scales]
  except (OSError, ValueError, KeyError, TypeError):
    pass
  return None


class LiveStiffness:
  """The servo's stiffness table. Starts with what earlier drives have shown and follows the learner while driving."""
  def __init__(self, state_path=None, live_path=None, tables=servo.EV6_TABLES):
    self.tables = tables
    self.live_path = live_path or LIVE_FILE
    self.scales = node_scales(load_state(state_path, tables))
    self.wanted = self.scales
    self.stamp = self._stamp()  # what is there already is from before this drive
    self.frame = 0
    self.table = self._table()

  def _table(self):
    return [k * s for k, s in zip(self.tables.stiffness, self.scales, strict=True)]

  def _stamp(self):
    try:
      stat = os.stat(self.live_path)
      return stat.st_mtime_ns, stat.st_ino  # two replacements can share one clock tick
    except OSError:
      return None

  def update(self):
    """Every frame of 10 ms, does something once a second."""
    self.frame += 1
    if self.frame % 100 == 0:
      stamp = self._stamp()
      if stamp != self.stamp:
        self.stamp = stamp
        self.wanted = read_scales(self.live_path, self.tables) or self.wanted
      if self.scales != self.wanted:
        self.scales = [s + min(max(w - s, -FADE), FADE) for s, w in zip(self.scales, self.wanted, strict=True)]
        self.table = self._table()
    return self.table


def live_stiffness(params=None, name="", bands=None, **paths):
  """None: steer with the original table."""
  try:
    if params is None:
      from openpilot.common.params import Params
      params = Params()
    if params.get(PARAM) != APPLY or not usable(params):
      return None
    return LiveStiffness(**({"state_path": state_file(params, name, bands)} | paths))
  except Exception:
    return None
