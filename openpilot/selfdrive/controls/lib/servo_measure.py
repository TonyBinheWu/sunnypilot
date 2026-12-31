"""Measures how much torque holds one degree of steering, per speed, from hands-off driving of any torque steered Hyundai, Kia or Genesis.

torque = stiffness(v) * angle + viscous(v) * rate + friction(v) * sign(rate) + roll(v) * roll + driver + offset

The start is the estimate of hkg_servo.py, scaled from the EV6. The logs move it as far as they have something to say, and every
speed also says how sure it is. Too little or contradicting data gives no table, and the car keeps the estimate.

Torque is counted in the units of the steering message, so a table holds for every torque limit of the same car.
"""
import json
import math
import os

import numpy as np

from openpilot.selfdrive.controls.lib import ev6_angle_servo as servo, ev6_servo_learning as learning

VERSION = 1
LOCAL_FILE = "/data/servo_tables.json"                                      # measured on this device
SHIPPED_FILE = os.path.join(os.path.dirname(__file__), "servo_tables.json")  # measured by others, part of the software
ROWS = ("stiffness", "viscous", "friction", "roll")

NODES = len(servo.SPEEDS)
SIZE = 3 * NODES + 3                    # scales of stiffness, viscous and friction per speed, scale of roll, driver, offset
# Frames from torque to angle. Delay and viscous friction look alike in a log, so it is the lead the servo steers with: the rest is in the table
DELAY = servo.ACTUATOR_FRAMES
SCALE_SD, NEIGHBOR_SD = (0.5, 0.5, 0.4), 0.25  # how far from the estimate, and how different from the next speed
NOISE_SHARE, FRAMES_TOGETHER = 0.045, 60       # as in ev6_servo_learning.py
MIN_ANGLE, MAX_ANGLE = 3.0, 90.0
MAX_RATE, MAX_CHANGE = 40.0, 250.0      # degrees/s and /s^2. A swinging wheel has inertia, which the table does not know
CALM_FRAMES = 201                       # without that around a frame that counts
NEED_SECONDS, NEED_CHUNKS = 20.0, 3     # of curves at one speed, from different segments
MAX_SD, MAX_SPREAD = 0.12, 0.2          # of the stiffness scale, and between both halves of the data
NEED_NODES = 3                          # speeds next to each other that have to be sure
LOW, HIGH = 0.5, 2.0                    # of the estimate


def prior(reference):
  """(mean, precision matrix) in the units of the unknowns. reference: CAN torque at full share"""
  mean = np.r_[np.ones(3 * NODES + 1), -0.1 * reference, 0.0]
  precision = np.diag(np.r_[np.repeat([1 / sd ** 2 for sd in SCALE_SD], NODES), 1 / 0.4 ** 2, 1 / (0.1 * reference) ** 2, 1 / (0.04 * reference) ** 2])
  for row in range(3):
    for n in range(NODES - 1):
      i, j = row * NODES + n, row * NODES + n + 1
      precision[[i, j], [i, j]] += 1 / NEIGHBOR_SD ** 2
      precision[[i, j], [j, i]] -= 1 / NEIGHBOR_SD ** 2
  return mean, precision


def hats(speed):
  """Share of every table entry at these speeds, as servo.interp takes them"""
  return np.column_stack([np.interp(speed, servo.SPEEDS, row) for row in np.eye(NODES)])


def chunk(pieces, base):
  """Sums of one segment. pieces: columns v, angle, CAN torque, driver torque, roll on a 100 Hz grid. base: CAN tables"""
  a, b, yy, seconds = np.zeros((SIZE, SIZE)), np.zeros(SIZE), 0.0, np.zeros(NODES)
  for s in pieces:
    if len(s) < CALM_FRAMES + DELAY:
      continue
    v, angle, rate, torque = s[:, 0], learning.smooth(s[:, 1]), learning.smooth(s[:, 1], 1), learning.smooth(s[:, 2])
    share = hats(v)
    x = np.column_stack([share * base.stiffness * angle[:, None], share * base.viscous * rate[:, None],
                         share * base.friction * np.tanh(rate / 1.5)[:, None], (share @ base.roll) * s[:, 4],
                         learning.smooth(s[:, 3]) / 100, np.ones(len(s))])
    wild = (np.abs(rate) > MAX_RATE) | (np.abs(np.gradient(rate, 0.01)) > MAX_CHANGE)
    calm = np.convolve(wild, np.ones(CALM_FRAMES), mode="same") < 0.5
    # Straight driving says nothing about stiffness, but its friction and offset would drown the curves
    use = (np.abs(angle) > MIN_ANGLE) & (np.abs(angle) < MAX_ANGLE) & calm & (v > 3.0) & (v < 25.0)
    seconds += share[use].sum(axis=0) / 100
    xs, ys = x[DELAY:][use[DELAY:]], torque[:-DELAY][use[DELAY:]]
    a, b, yy = a + xs.T @ xs, b + xs.T @ ys, yy + float(ys @ ys)
  if seconds.sum() < 0.5 or not (np.isfinite(a).all() and np.isfinite(b).all()):
    return None
  return {"a": a, "b": b, "yy": yy, "seconds": seconds}


def add(chunks):
  return tuple(sum(c[key] for c in chunks) for key in ("a", "b", "yy"))


def solve(chunks, reference):
  """(unknowns, their standard deviations)"""
  mean, precision = prior(reference)
  noise = (NOISE_SHARE * reference) ** 2 * FRAMES_TOGETHER
  a, b, _ = add(chunks)
  covariance = np.linalg.inv(a / noise + precision)
  return covariance @ (b / noise + precision @ mean), np.sqrt(np.diag(covariance))


def leftover(chunks, w):
  a, b, yy = add(chunks)
  return float(w @ a @ w - 2 * b @ w + yy)


def halves(chunks):
  groups, seconds = ([], []), [0.0, 0.0]
  for c in sorted(chunks, key=lambda c: -c["seconds"].sum()):
    i = int(seconds[1] < seconds[0])
    groups[i].append(c)
    seconds[i] += c["seconds"].sum()
  return groups


def longest_run(flags):
  best = run = 0
  for flag in flags:
    run = run + 1 if flag else 0
    best = max(best, run)
  return best


def measure(chunks, base, reference):
  """What the logs say: a dict with tables in CAN torque, how sure every speed is, and the reason why it cannot be used or None"""
  if not chunks:
    return {"problem": "沒有可用的過彎資料", "seconds": [0.0] * NODES}
  w, sd = solve(chunks, reference)
  scales = w[:3 * NODES].reshape(3, NODES)
  groups = halves(chunks)
  seconds = sum(c["seconds"] for c in chunks)
  counts = sum((c["seconds"] > 1.0).astype(int) for c in chunks)
  result = {"seconds": seconds.tolist(), "scales": scales[0].tolist(), "sd": sd[:NODES].tolist()}

  if len(chunks) < 2:
    sure, better = np.zeros(NODES, bool), False
  else:
    fits = [solve(g, reference)[0] for g in groups]
    spread = np.abs(fits[0][:NODES] - fits[1][:NODES])
    sure = (seconds >= NEED_SECONDS) & (counts >= NEED_CHUNKS) & (sd[:NODES] <= MAX_SD) & (spread <= MAX_SPREAD)
    # A table from one half has to explain the other half better than the estimate
    estimate = prior(reference)[0]
    better = leftover(groups[1], fits[0]) + leftover(groups[0], fits[1]) < sum(leftover(g, estimate) for g in groups)
  result["sure"] = sure.tolist()

  problem = None
  if longest_run(sure) < NEED_NODES:
    problem = "過彎資料還不夠，或前後結果不一致"
  elif not better:
    problem = "量測結果沒有比換算值準"
  elif scales.min() < LOW or scales.max() > HIGH:
    problem = "結果和換算值差太多，請確認線束與胎壓"
  result["problem"] = problem
  roll = float(np.clip(w[3 * NODES], LOW, HIGH))
  result["tables"] = {name: [float(x) for x in row] for name, row in
                      zip(ROWS, (*(np.array(b) * s for b, s in zip((base.stiffness, base.viscous, base.friction), scales, strict=True)),
                                 np.array(base.roll) * roll), strict=True)}
  return result


def entry(result):
  """What is stored for a car"""
  return {"tables": {k: [round(x, 5) for x in row] for k, row in result["tables"].items()}, "seconds": round(sum(result["seconds"])),
          "sure": result["sure"]}


def checked(stored, base):
  """servo tables in CAN torque from a stored entry, None if there is anything odd about it"""
  try:
    rows = [[float(x) for x in stored["tables"][name]] for name in ROWS]
    limits = (base.stiffness, base.viscous, base.friction, base.roll)
    if all(len(row) == NODES and all(math.isfinite(x) and LOW - 1e-3 <= x / b <= HIGH + 1e-3 for x, b in zip(row, own, strict=True))
           for row, own in zip(rows, limits, strict=True)):
      return servo.Tables(*rows, base.gain)
  except (KeyError, TypeError, ValueError, ZeroDivisionError):
    pass
  return None


def read(path):
  try:
    with open(path, encoding="utf-8") as f:
      data = json.load(f)
    return data["cars"] if data["version"] == VERSION and isinstance(data["cars"], dict) else {}
  except (OSError, ValueError, KeyError, TypeError):
    return {}


def stored(name, base, paths=None):
  """The table of a car, the one measured on this device first"""
  for path in paths or (LOCAL_FILE, SHIPPED_FILE):
    cars = read(path)
    if name in cars and (tables := checked(cars[name], base)) is not None:
      return tables
  return None


def write(path, name, value):
  """value None: forget this car. Readers see the old or the new file, never half of one."""
  cars = read(path)
  if value is None:
    cars.pop(name, None)
  else:
    cars[name] = value
  temporary = f"{path}.tmp"
  with open(temporary, "w", encoding="utf-8") as f:
    json.dump({"version": VERSION, "cars": cars}, f, ensure_ascii=False, indent=1, sort_keys=True)
    f.write("\n")
  os.replace(temporary, path)
