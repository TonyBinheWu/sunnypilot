#!/usr/bin/env python3
"""Sharp turns of the last drives: did the model ask for too little, was it held back, out of torque, or not followed?

Run with the car off:  cd /data/openpilot && PYTHONPATH=. python3 tools/ev6/turn_check.py --at 18:35
Without --at it lists the last turns. Times are Taiwan time. Prints no position.
From andy741217/carrotpilot angle-servo ea8e02806.
"""
import argparse
import os
import sys
import time
from pathlib import Path

import numpy as np

SHARP = 40.0      # degrees at the steering wheel
TAIWAN = 8 * 3600
FULL = 0.97       # share of the largest torque
DRIVER = 250.0   # driver torque from which on the car counts it as steering. Against the turn, openpilot has to give way
LATE = 0.31       # s, the wanted angle is meant for this much later


def events(path):
  import zstandard
  from openpilot.cereal import log
  data = path.read_bytes()
  if data[:4] == b"\x28\xb5\x2f\xfd":
    data = zstandard.ZstdDecompressor().stream_reader(data, read_across_frames=True).read()
  yield from log.Event.read_multiple_bytes(data)


class Reader:
  """Rows: time, speed, angle, angle asked by the model, angle after openpilot's limits, torque, active, driver steers, blinker,
  torque at the steering wheel."""
  def __init__(self):
    self.car = self.control = self.params = None
    self.torque = self.last = 0.0
    self.model = None
    self.clock = None
    self.rows = []

  def feed(self, e):
    kind, t = e.which(), e.logMonoTime / 1e9
    if kind == "carState":
      self.car = e.carState
    elif kind == "carControl":
      self.control = e.carControl
    elif kind == "carOutput":
      self.torque = e.carOutput.actuatorsOutput.torque
    elif kind == "liveParameters":
      self.params = e.liveParameters
    elif kind == "modelV2":
      self.model = e.modelV2.action.desiredCurvature
    elif kind == "clocks" and e.clocks.wallTimeNanos > 1.6e18:
      self.clock = e.clocks.wallTimeNanos / 1e9 - t
    elif kind == "controlsState" and None not in (self.car, self.control, self.params, self.model) and t - self.last > 0.035:
      self.last = t
      cs, c = self.car, e.controlsState
      angle, degrees = cs.steeringAngleDeg - self.params.angleOffsetDeg, -2534 * (1 + 0.00085 * cs.vEgo ** 2)
      self.rows.append((t, cs.vEgo, angle, angle + (self.model - c.curvature) * degrees, angle + (c.desiredCurvature - c.curvature) * degrees,
                        self.torque, self.control.latActive, cs.steeringPressed, cs.leftBlinker or cs.rightBlinker, cs.steeringTorque))


def turns(rows):
  """Stretches of sharp steering or sharp request, joined when less than 1.5 s apart."""
  sharp = (np.maximum(np.abs(rows[:, 2]), np.abs(rows[:, 4])) > SHARP) & (rows[:, 1] > 1.5)
  found = []
  for i in np.flatnonzero(sharp):
    if found and rows[i, 0] - rows[found[-1][1], 0] < 1.5 and np.sign(rows[i, 2]) == np.sign(rows[found[-1][1], 2]):
      found[-1][1] = i
    else:
      found.append([i, i])
  return [(a, b) for a, b in found if rows[b, 0] - rows[a, 0] > 0.6]


def judge(r):
  """r: rows of one turn, a second longer at both ends. (numbers, verdicts)"""
  sign = np.sign(r[np.abs(r[:, 2]).argmax(), 2]) or 1.0
  t, angle, model, limited, torque = r[:, 0], sign * r[:, 2], sign * r[:, 3], sign * r[:, 4], np.abs(r[:, 5])
  step = np.median(np.diff(t))
  asked = np.interp(t - LATE, t, limited)     # what should be there now
  active, sensor = r[:, 6] > 0, sign * r[:, 9]
  # the wheel's own inertia also shows up at the sensor, against the turn. Only torque into the turn is surely a hand
  hands, against = (r[:, 7] > 0) & (sensor > 0), sensor < -DRIVER
  use = active & ~hands & (np.maximum(angle, asked) > 20)
  n = {"angle": angle.max(), "model": model[active].max() if active.any() else 0.0, "limited": limited[active].max() if active.any() else 0.0,
       "hands": (hands & active).sum() * step, "against": (against & active).sum() * step,
       "sensor": (sensor.min(), sensor.max()),
       "full": (use & (torque > FULL)).sum() * step, "torque": torque[active].max() if active.any() else 0.0,
       "held": (use & (model - limited > np.maximum(8.0, 0.12 * np.abs(model)))).sum() * step,
       "short": float((asked - angle)[use].max()) if use.any() else 0.0, "speed": r[:, 1].mean() * 3.6}
  verdicts = []
  if active.mean() < 0.5:
    return n, ["OP 沒有在轉"]
  if n["hands"] > 0.5:
    verdicts.append(f"有人順著幫忙轉 {n['hands']:.1f} 秒")
  if n["against"] > 0.1:
    verdicts.append(f"感測到反方向的力，OP 被迫減力 {n['against']:.1f} 秒")
  if n["full"] > 0.3:
    verdicts.append(f"力道到頂 {n['full']:.1f} 秒")
  if n["held"] > 0.3:
    verdicts.append(f"模型要更彎，被安全限制壓住 {n['held']:.1f} 秒")
  if n["short"] > max(12.0, 0.15 * n["limited"]):
    verdicts.append(f"沒跟上，最多差 {n['short']:.0f} 度")
  return n, verdicts or ["有跟上模型"]


def find_logs(root):
  """(time of the last write, file) of every full log. The folder's own time changes when files in it are deleted."""
  found = []
  for folder in Path(root).iterdir():
    path = next((p for n in ("rlog.zst", "rlog") if (p := folder / n).is_file()), None)
    if path is not None:
      found.append((path.stat().st_mtime, path))
  return sorted(found)


def away(stamp, minutes):
  """Minutes between a moment and a time of day in Taiwan."""
  return abs(((stamp + TAIWAN) / 60 - minutes + 720) % 1440 - 720)


def drives(logs):
  """One line per stretch of logs without a gap."""
  spans = []
  for stamp, _ in logs:
    if spans and stamp - spans[-1][1] < 180:
      spans[-1][1:] = [stamp, spans[-1][2] + 1]
    else:
      spans.append([stamp, stamp, 1])
  return [f"  {time.strftime('%m/%d %H:%M', time.gmtime(a - 60 + TAIWAN))} - {time.strftime('%H:%M', time.gmtime(b + TAIWAN))}  {n} 段" for a, b, n in spans]


def main():
  parser = argparse.ArgumentParser()
  parser.add_argument("root", nargs="?")
  parser.add_argument("--at", help="HH:MM, Taiwan time, with a timeline of the turns within 2 minutes")
  parser.add_argument("--segments", type=int, default=40)
  args = parser.parse_args()
  if args.root is None:
    from openpilot.system.hardware.hw import Paths
    from openpilot.common.params import Params
    if not Params().get_bool("IsOffroad"):
      sys.exit("請先熄火再執行")
    args.root = Paths.log_root()
  os.nice(15)

  logs = find_logs(args.root)
  chosen = logs
  if args.at:
    hour, minute = (int(x) for x in args.at.split(":"))
    chosen = [x for x in logs if away(x[0], hour * 60 + minute) <= 5]
  chosen = chosen[-args.segments:]

  lines, reader, looked = [], Reader(), 0
  for _, path in chosen:
    reader.rows, reader.last = [], 0.0
    try:
      for e in events(path):
        reader.feed(e)
    except Exception:  # cut off by a power loss
      pass
    looked += 1
    if len(reader.rows) < 50:
      continue
    rows = np.array(reader.rows, dtype=float)
    for a, b in turns(rows):
      r = rows[max(0, np.searchsorted(rows[:, 0], rows[a, 0] - 1)):np.searchsorted(rows[:, 0], rows[b, 0] + 1)]
      n, verdicts = judge(r)
      if (r[:, 6] > 0).mean() < 0.5 and not args.at:
        continue
      stamp = r[0, 0] + (reader.clock or 0)
      clock = time.strftime("%m/%d %H:%M:%S", time.gmtime(stamp + TAIWAN)) if reader.clock else "?"
      if args.at and reader.clock and away(stamp, hour * 60 + minute) > 2.5:
        continue
      lines.append(f"[{clock}] {n['speed']:.0f}km/h 模型要 {n['model']:.0f} 限制後 {n['limited']:.0f} 實際 {n['angle']:.0f} 度 " +
                   f"力道最大 {100 * n['torque']:.0f}% 感測 反{max(0, -n['sensor'][0]):.0f} 順{max(0, n['sensor'][1]):.0f}")
      lines.append(f"  => {'；'.join(verdicts)}")
      if args.at:
        for q in r[::max(1, int(0.5 / np.median(np.diff(r[:, 0]))))]:
          marks = ("" if q[6] else " OP關") + (" 手" if q[7] else "")
          lines.append(f"  {q[0] - r[0, 0]:4.1f}s {q[1] * 3.6:3.0f}km/h 模型{q[3]:5.0f} 限制後{q[4]:5.0f} 實際{q[2]:5.0f} " +
                       f"力{100 * q[5]:4.0f}% 感測{q[9]:5.0f}{marks}")
  print(f"EV6TURN v3 segments={looked}")
  print("\n".join(lines if args.at else lines[-30:]) or "沒有找到大彎")
  if not lines:
    print("車上有的紀錄：")
    print("\n".join(drives(logs)[-12:]) or "一段都沒有")


if __name__ == "__main__":
  main()
