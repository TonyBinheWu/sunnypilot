#!/usr/bin/env python3
"""Measures the torque table of a car for the angle servo from its own logs.

On the device, car off:   cd /data/openpilot && PYTHONPATH=. python3 tools/ev6/car_table.py            only shows the result
                          the same with --install   the angle servo uses it from the next start, --remove takes it away again
Elsewhere:                PYTHONPATH=.:opendbc_repo python3 tools/ev6/car_table.py <folders or rlog files>  [--json table.json]

Only reads logs. Prints no position, date or route name.
"""
import argparse
import os
import sys
import time
from pathlib import Path

from openpilot.selfdrive.controls import ev6_servo_learner as learner
from openpilot.selfdrive.controls.lib import ev6_angle_servo as servo, hkg_servo, servo_measure


class Collector(learner.Collector):
  """Rows with the torque in CAN units"""
  def feed(self, e):
    super().feed(e)
    if e.which() == "carOutput":
      self.torque = e.carOutput.actuatorsOutput.torqueOutputCan


def logs(roots):
  """rlogs, newest first"""
  found = []
  for root in map(Path, roots):
    files = [root] if root.is_file() else [p for p in root.rglob("*") if p.is_file() and "rlog" in p.name and "qlog" not in p.name]
    found += [p for p in files if not p.name.endswith((".lock", ".tmp"))]
  return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)


class Car:
  def __init__(self, CP):
    self.name, self.fingerprint = hkg_servo.name(CP) or "kia_ev6", str(CP.carFingerprint)
    self.ev6 = hkg_servo.measured(CP)
    self.base = hkg_servo.can_tables(CP)
    self.reference = hkg_servo.reference(CP)
    self.chunks, self.segments = [], 0


def read(path, cars):
  """Adds the segment to its car. True if it had curves"""
  from openpilot.cereal import car as car_capnp
  collector, key = Collector(), None
  for e in learner.log_events(path):
    kind = e.which()
    if kind == "carParams" and key is None:
      with car_capnp.CarParams.from_bytes(e.carParams.as_builder().to_bytes()) as CP:
        if not hkg_servo.supported(CP):
          return False
        key = hkg_servo.name(CP)
        if key not in cars:
          cars[key] = Car(CP)
    elif kind in learner.SERVICES:
      collector.feed(e)
  if key is None:
    return False
  cars[key].segments += 1
  chunk = servo_measure.chunk([p[:, :5] for p in collector.take()], cars[key].base)
  if chunk is not None:
    cars[key].chunks.append(chunk)
  return chunk is not None


def report(car, result):
  print(f"CARTABLE v1 {car.fingerprint} segments={car.segments} curves={sum(result['seconds']):.0f}s")
  if "tables" in result:
    print("  km/h  彎道秒  每度力道  對換算值   誤差   可信")
    for i, v in enumerate(servo.SPEEDS):
      if v <= 25:
        seconds, hold, scale, sd = result["seconds"][i], result["tables"]["stiffness"][i], result["scales"][i], result["sd"][i]
        print(f"  {v * 3.6:4.0f} {seconds:7.0f} {hold:9.2f} {scale:8.2f}x ±{sd:.2f}   {'是' if result['sure'][i] else '-'}")
  print(f"  結果：{result['problem'] or '可以使用'}")


def main():
  parser = argparse.ArgumentParser()
  parser.add_argument("roots", nargs="*")
  parser.add_argument("--segments", type=int, default=400, help="newest logs to look at")
  parser.add_argument("--minutes", type=float, default=20)
  parser.add_argument("--json", type=Path, help="write usable tables of all cars to this file")
  parser.add_argument("--install", action="store_true", help="use the table of this car on this device")
  parser.add_argument("--remove", action="store_true")
  args = parser.parse_args()

  mine = None
  if not args.roots or args.install or args.remove:
    from openpilot.common.params import Params
    from openpilot.system.hardware.hw import Paths
    params = Params()
    if not params.get_bool("IsOffroad"):
      sys.exit("請先熄火再執行")
    args.roots = args.roots or [Paths.log_root()]
    mine = learner.car_tables(params)[0]
  if args.remove:
    servo_measure.write(servo_measure.LOCAL_FILE, mine, None)
    print("已移除，下次發動改回換算值")
    return

  os.nice(15)
  deadline, cars, broken = time.monotonic() + args.minutes * 60, {}, 0
  files = logs(args.roots)[:args.segments]
  for i, path in enumerate(files):
    if time.monotonic() > deadline:
      break
    try:
      read(path, cars)
    except Exception:  # cut off by a power loss, or a log of another version
      broken += 1
    if i % 20 == 19:
      print(f"... {i + 1}/{len(files)}", file=sys.stderr, flush=True)
  if broken:
    print(f"略過 {broken} 段讀不出來的紀錄")
  if not cars:
    print("沒有找到扭力轉向的現代、起亞、捷尼賽思行車紀錄")
  for key, car in cars.items():
    result = servo_measure.measure(car.chunks, car.base, car.reference)
    report(car, result)
    if result["problem"]:
      continue
    if args.json:
      servo_measure.write(args.json, key, servo_measure.entry(result))
    if args.install and key == mine:
      if car.ev6:
        print("  EV6 已有實測表，不需要安裝")
      else:
        servo_measure.write(servo_measure.LOCAL_FILE, key, servo_measure.entry(result))
        print("  已安裝，下次發動生效。角度伺服仍需自行開啟")


if __name__ == "__main__":
  main()
