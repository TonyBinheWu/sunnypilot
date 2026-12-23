#!/usr/bin/env python3
"""Learns the angle servo's stiffness table from the messages of the running drive. See lib/ev6_servo_learning.py.

Status:           cd /data/openpilot && PYTHONPATH=. python3 openpilot/selfdrive/controls/ev6_servo_learner.py --status
Start over:       the same with --reset
From old drives:  the same with --from-logs, car off. Not needed, saves driving the first minutes again
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

from openpilot.selfdrive.controls.lib import ev6_angle_servo as servo, ev6_servo_learning as learning

SERVICES = ("carControl", "carState", "carOutput", "liveParameters", "controlsState")
PERIOD = 0.1          # s between looks at the queues
MINUTE = 60.0         # s of driving taken in at once
MIN_PIECE = 3.0       # s
TARGET_LEAD = 0.31    # s, the wanted angle is meant for this much later


class Collector:
  """Turns messages in the order of their time into rows for the learning."""
  def __init__(self, geometry=1.0):
    self.geometry = geometry  # hkg_servo.geometry_ratio
    self.car = self.control = self.params = None
    self.torque = self.last = 0.0
    self.rows = []

  def feed(self, e):
    kind = e.which()
    if kind == "carState":
      self.car = e.carState
    elif kind == "carOutput":
      self.torque = e.carOutput.actuatorsOutput.torque
    elif kind == "carControl":
      self.control = e.carControl
    elif kind == "liveParameters":
      self.params = e.liveParameters
    elif kind == "controlsState" and None not in (self.car, self.control, self.params):
      c, cs, t = e.controlsState, self.car, e.logMonoTime / 1e9
      if t - self.last < 0.005:
        return
      self.last = t
      ok = self.control.latActive and not cs.steeringPressed and cs.vEgo > 3.0 and not cs.steerFaultTemporary
      self.rows.append((t, cs.vEgo, cs.steeringAngleDeg - self.params.angleOffsetDeg, self.torque, cs.steeringTorque, self.params.roll,
                        c.desiredCurvature, c.curvature, ok))

  def seconds(self):
    return self.rows[-1][0] - self.rows[0][0] if self.rows else 0.0

  def take(self):
    """Hands-off steering on an even 100 Hz grid, see learning.chunk."""
    rows, self.rows = self.rows, []
    return pieces(np.array(rows, dtype=float), self.geometry)


def pieces(data, geometry=1.0):
  if len(data) < 100:
    return []
  good = (data[:, 8] > 0) & np.isfinite(data).all(axis=1) & (np.diff(data[:, 0], prepend=data[0, 0]) < 0.05)
  edges = np.flatnonzero(np.diff(np.r_[0, good.astype(int), 0]))
  result = []
  for a, b in zip(edges[::2], edges[1::2], strict=True):
    s = data[a:b]
    if s[-1, 0] - s[0, 0] < MIN_PIECE:
      continue
    t = np.arange(s[0, 0], s[-1, 0], 0.01)
    v, angle, torque, driver, roll, wanted, actual = (np.interp(t, s[:, 0], s[:, i]) for i in range(1, 8))
    lead = int(TARGET_LEAD * 100)
    earlier = np.r_[np.full(lead, wanted[0]), wanted[:-lead]]
    # the curvature signals share a sign, the angle has the other one
    degrees = -2534 * geometry * (1 + 0.00085 * v ** 2)
    result.append(np.column_stack([v, angle, torque, driver, roll, angle + (earlier - actual) * degrees]))
  return result


def write(path, text):
  """Readers see the old or the new file, never half of one."""
  temporary = f"{path}.tmp"
  with open(temporary, "w") as f:
    f.write(text)
  os.replace(temporary, path)


def start_over(params, state_path=None, live_path=None, tables=servo.EV6_TABLES):
  """Forgets what was learned. The last state stays next to it as .old."""
  state_path, live_path = state_path or learning.STATE_FILE, live_path or learning.LIVE_FILE
  if os.path.exists(state_path):
    os.replace(state_path, f"{state_path}.old")
  state = learning.new_state(tables)
  write(state_path, json.dumps(state))
  if os.path.exists(live_path):
    write(live_path, learning.live_text(state, tables))
  params.put(learning.STATUS_PARAM, "已清除，重新學習 | " + learning.status(state))
  params.put_bool(learning.RESET_PARAM, False)


class Learner:
  def __init__(self, mode, put_status, state_path=None, live_path=None, usable=lambda: True, tables=servo.EV6_TABLES, geometry=1.0):
    self.state_path, self.live_path = state_path or learning.STATE_FILE, live_path or learning.LIVE_FILE
    self.tables, self.geometry = tables, geometry
    self.state = learning.load_state(self.state_path, tables)
    self.mode, self.put_status, self.usable = mode, put_status, usable
    self.collector = Collector(geometry)

  def minute(self):
    """True if the table changed."""
    driven = self.collector.take()
    if not self.usable():
      self.put_status("已暫停：自訂最大轉向扭力時不學習")
      return False
    if not learning.add_minute(self.state, driven, self.mode, self.tables):
      return False
    changed = learning.step(self.state)
    write(self.state_path, json.dumps(self.state))
    if changed:
      write(self.live_path, learning.live_text(self.state, self.tables))
    self.put_status(learning.status(self.state))
    return changed

  def feed(self, messages):
    for e in sorted(messages, key=lambda e: e.logMonoTime):
      self.collector.feed(e)
    return self.collector.seconds() >= MINUTE and self.minute()


def details(state):
  lines = [learning.status(state)]
  for band, store in zip(learning.BANDS, state["bands"], strict=True):
    scale, problem = learning.estimate(store["chunks"])
    lines.append(f"{band.name}速 {band.low * 3.6:.0f}-{band.high * 3.6:.0f} km/h: 彎道 {sum(c['seconds'] for c in store['chunks']):.0f} 秒 "
                 + f"/ {len(store['chunks'])} 段, 量到 {scale:.2f}, 套用 {store['scale']:.2f}" + (f" ({problem})" if problem else ""))
    for mode, name in ((None, "舊版"), (0, "伺服關"), (1, "到 85"), (2, "到 125")):
      rows = [c for c in store["chunks"] if c["mode"] == mode]
      if rows:
        seconds = sum(c["seconds"] for c in rows)
        error = (sum(c["miss"] ** 2 * c["seconds"] for c in rows) / seconds) ** 0.5
        lines.append(f"  {name}: 彎道角度誤差 {error:.2f} 度 ({seconds:.0f} 秒)")
  return "\n".join(lines)


def log_events(path):
  import zstandard
  from openpilot.cereal import log
  data = path.read_bytes()
  if data[:4] == b"\x28\xb5\x2f\xfd":
    data = zstandard.ZstdDecompressor().stream_reader(data, read_across_frames=True).read()
  yield from log.Event.read_multiple_bytes(data)


def from_logs(root, newest=200, tables=servo.EV6_TABLES, geometry=1.0):
  """A new state from the drives on the device."""
  state = learning.new_state(tables)
  folders = sorted((p for p in Path(root).iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)[-newest:]
  for i, folder in enumerate(folders):
    full = next((p for n in ("rlog.zst", "rlog") if (p := folder / n).is_file()), None)
    collector, mode = Collector(geometry), None
    try:
      for e in log_events(full) if full else ():
        if e.which() == "initData":
          mode = next((int(x.value or b"0") for x in e.initData.params.entries if x.key == "Ev6AngleServo"), None)
        elif e.which() in SERVICES:
          collector.feed(e)
      learning.add_minute(state, collector.take(), mode, tables)
    except Exception:  # cut off by a power loss, or a log of another version
      pass
    if i % 10 == 9:
      print(f"... {i + 1}/{len(folders)}  {learning.status(state)}", flush=True)
  learning.step(state)
  return state


def car_tables(params):
  """(name, bands, tables, geometry) of the car, those of the EV6 if there is none yet"""
  from openpilot.cereal import car
  from openpilot.selfdrive.controls.lib import hkg_servo
  raw = params.get("CarParams") or params.get("CarParamsPersistent")
  if raw:
    with car.CarParams.from_bytes(raw) as CP:
      if hkg_servo.supported(CP):
        return hkg_servo.name(CP), hkg_servo.bands(CP, params), hkg_servo.tables(CP, params), hkg_servo.geometry_ratio(CP)
  return "", None, servo.EV6_TABLES, 1.0


def main():
  parser = argparse.ArgumentParser()
  for name in ("--status", "--reset", "--from-logs"):
    parser.add_argument(name, action="store_true")
  args, _ = parser.parse_known_args()
  from openpilot.common.params import Params
  params = Params()
  name, bands, tables, geometry = car_tables(params)
  path = learning.state_file(params, name, bands)
  if args.status:
    print(details(learning.load_state(path, tables)))
    return

  if args.reset or args.from_logs:
    if not params.get_bool("IsOffroad"):
      sys.exit("請先熄火再執行")
    if args.reset:
      start_over(params, path, tables=tables)
    else:
      from openpilot.system.hardware.hw import Paths
      state = from_logs(Paths.log_root(), tables=tables, geometry=geometry)
      write(path, json.dumps(state))
      params.put(learning.STATUS_PARAM, learning.status(state))
    print(details(learning.load_state(path, tables)))
    return

  from openpilot.cereal import messaging
  from openpilot.common.swaglog import cloudlog
  if params.get_bool(learning.RESET_PARAM):
    start_over(params, path, tables=tables)
    cloudlog.event("ev6_servo_learner reset")
  # goes on as usual, the manager ends it if this was all there was to do

  os.nice(10)
  learner = Learner(params.get("Ev6AngleServo"), lambda text: params.put(learning.STATUS_PARAM, text), path,
                    usable=lambda: learning.usable(params), tables=tables, geometry=geometry)
  socks = [messaging.sub_sock(s) for s in SERVICES]
  while True:
    time.sleep(PERIOD)
    messages = [e for sock in socks for e in messaging.drain_sock(sock)]
    try:
      if learner.feed(messages):
        cloudlog.event("ev6_servo_learner", scales=[b["scale"] for b in learner.state["bands"]])
    except Exception:  # learning is optional
      cloudlog.exception("ev6_servo_learner")
      learner.collector = Collector(geometry)


if __name__ == "__main__":
  main()
