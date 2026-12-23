#!/usr/bin/env python3
"""Measure the EV6 steering from the drives stored on the device and print a short summary to paste.

Run on the device with the car off:  cd /data/openpilot && PYTHONPATH=. python3 tools/ev6/steer_fit.py
Only reads logs. Prints no position, date or route name.
"""
import argparse
import os
import sys
import time
from pathlib import Path

import numpy as np

MIN_SPEED = 15.0                       # m/s, slower driving has been measured already
BINS = [15, 19, 22, 25, 28, 31, 40]
DELAYS = [6, 12, 18]                   # frames of 10 ms between torque and angle
WINDOW = 31


def derivative_filters(window=WINDOW, order=3, dt=0.01):
  """Least squares polynomial smoothing: value, first and second derivative."""
  half = window // 2
  fit = np.linalg.pinv(np.vander(np.arange(-half, half + 1) * dt, order + 1, increasing=True))
  return fit[0], fit[1], 2 * fit[2]


FILTERS = derivative_filters()


def smooth(x, derivative=0):
  half = WINDOW // 2
  return np.convolve(np.pad(x, half, mode="edge"), FILTERS[derivative][::-1], mode="valid")


def moving(x, seconds):
  n = min(int(seconds * 100), len(x) - 1) | 1
  return np.convolve(np.pad(x, n // 2, mode="edge"), np.ones(n) / n, mode="valid")


def events(path):
  import zstandard
  from openpilot.cereal import log
  data = path.read_bytes()
  if data[:4] == b"\x28\xb5\x2f\xfd":
    data = zstandard.ZstdDecompressor().stream_reader(data, read_across_frames=True).read()
  yield from log.Event.read_multiple_bytes(data)


def fast_enough(path):
  """From the small log: more than 10 s of steering above MIN_SPEED."""
  hits = active = total = 0
  for e in events(path):
    kind = e.which()
    if kind == "carControl":
      active = e.carControl.latActive
    elif kind == "carState":
      total += 1
      hits += bool(active and e.carState.vEgo > MIN_SPEED)
  return total and hits > total / 6


def rows(path):
  car = control = params = None
  torque, last, out = 0.0, 0.0, []
  for e in events(path):
    kind = e.which()
    if kind == "carState":
      car = e.carState
    elif kind == "carOutput":
      torque = e.carOutput.actuatorsOutput.torque
    elif kind == "carControl":
      control = e.carControl
    elif kind in ("liveParameters", "vehicleParameters"):
      params = getattr(e, kind)
    elif kind == "controlsState" and None not in (car, control, params):
      c, t = e.controlsState, e.logMonoTime / 1e9
      if t - last < 0.005:
        continue
      last = t
      ok = control.latActive and not car.steeringPressed and car.vEgo > MIN_SPEED and not car.leftBlinker and not car.rightBlinker
      out.append((t, car.vEgo, car.steeringAngleDeg - params.angleOffsetDeg, torque, car.steeringTorque, params.roll, c.desiredCurvature, c.curvature, ok))
  return np.array(out, dtype=float)


def pieces(data):
  """Uninterrupted steering of at least 6 s on an even 100 Hz grid."""
  if len(data) < 600:
    return []
  good = (data[:, 8] > 0) & (np.diff(data[:, 0], prepend=data[0, 0]) < 0.05)
  edges = np.flatnonzero(np.diff(np.r_[0, good.astype(int), 0]))
  result = []
  for a, b in zip(edges[::2], edges[1::2], strict=True):
    s = data[a:b]
    if len(s) > 1 and s[-1, 0] - s[0, 0] > 6:
      t = np.arange(s[0, 0], s[-1, 0], 0.01)
      result.append(np.column_stack([np.interp(t, s[:, 0], s[:, i]) for i in range(1, 8)]))
  return result


def regressors(s, delay):
  v, angle, torque, driver, roll = s[:, 0], s[:, 1], s[:, 2], s[:, 3], s[:, 4]
  rate = smooth(angle, 1)
  x = np.column_stack([smooth(angle), rate, np.tanh(rate / 1.5), roll, smooth(driver) / 100, np.ones(len(s))])
  return x[delay:], smooth(torque)[:len(s) - delay], v[delay:]


def fit(parts, lo, hi, delay):
  xs, ys = [], []
  for s in parts:
    x, y, v = regressors(s, delay)
    m = (v >= lo) & (v < hi)
    xs.append(x[m])
    ys.append(y[m])
  x, y = np.vstack(xs), np.concatenate(ys)
  if len(y) < 1500:
    return None
  b = np.linalg.lstsq(x, y, rcond=None)[0]
  return b, 1 - ((y - x @ b) ** 2).sum() / max(((y - y.mean()) ** 2).sum(), 1e-9)


def report(parts, segments):
  print(f"EV6FIT v1 segments={segments} pieces={len(parts)} seconds={sum(map(len, parts)) / 100:.0f}")
  for lo, hi in zip(BINS, BINS[1:], strict=False):
    inside = [(s, (s[:, 0] >= lo) & (s[:, 0] < hi)) for s in parts]
    seconds = sum(m.sum() for _, m in inside) / 100
    if seconds < 15:
      print(f"[{lo * 3.6:.0f}-{hi * 3.6:.0f}km/h] s={seconds:.0f} too short")
      continue
    pool = np.vstack([s[m] for s, m in inside])
    v, angle, torque, curvature = pool[:, 0], pool[:, 1], pool[:, 2], pool[:, 6]
    turning = np.abs(curvature) > 2e-4
    ratio = np.median(angle[turning] / curvature[turning]) if turning.sum() > 200 else np.nan
    error = (pool[:, 5] - curvature) * (ratio if np.isfinite(ratio) else -3500)
    slow = [], []
    for s, m in inside:
      if m.sum() > 1000:
        wanted = s[:, 1] + (s[:, 5] - s[:, 6]) * (ratio if np.isfinite(ratio) else -3500)
        for store, signal in zip(slow, (s[:, 1], wanted), strict=True):
          store.append((moving(signal, 1.5) - moving(signal, 12))[m])
    sway = [np.concatenate(x).std() if x else np.nan for x in slow]
    print(f"[{lo * 3.6:.0f}-{hi * 3.6:.0f}km/h] s={seconds:.0f} v={v.mean():.1f} ang_rms={angle.std():.2f} ang95={np.percentile(np.abs(angle), 95):.2f} "
          f"tq_rms={torque.std():.3f} tq95={np.percentile(np.abs(torque), 95):.3f} K={ratio:.0f} err_rms={error.std():.2f} sway={sway[0]:.3f}/{sway[1]:.3f}")
    for delay in DELAYS:
      full = fit(parts, lo, hi, delay)
      halves = [fit(parts[i::2], lo, hi, delay) for i in (0, 1)]
      if full is None:
        break
      b, r2 = full
      check = "/".join("-" if h is None else f"{h[0][0]:.4f}" for h in halves)
      print(f"  d{delay * 10} k={b[0]:.4f} ({check}) c={b[1]:.4f} F={b[2]:.4f} roll={b[3]:.2f} drv={b[4]:.3f} off={b[5]:.3f} R2={r2:.2f}")


def main():
  parser = argparse.ArgumentParser()
  parser.add_argument("root", nargs="?")
  parser.add_argument("--segments", type=int, default=40)
  parser.add_argument("--minutes", type=float, default=10)
  args = parser.parse_args()
  if args.root is None:
    from openpilot.common.hardware.hw import Paths
    from openpilot.common.params import Params
    if not Params().get_bool("IsOffroad"):
      sys.exit("請先熄火再執行")
    args.root = Paths.log_root()
  os.nice(15)
  deadline = time.monotonic() + args.minutes * 60
  folders = sorted((p for p in Path(args.root).iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
  parts, used, looked = [], 0, 0
  for folder in folders:
    if used >= args.segments or time.monotonic() > deadline:
      break
    small, full = ([p for n in names if (p := folder / n).is_file()] for names in (("qlog.zst", "qlog"), ("rlog.zst", "rlog")))
    if not full:
      continue
    looked += 1
    if looked % 20 == 0:
      print(f"... 已檢查 {looked} 段，找到 {used} 段", file=sys.stderr, flush=True)
    try:
      if small and not fast_enough(small[0]):
        continue
      found = pieces(rows(full[0]))
    except Exception as e:  # logs of other versions or cut off by a power loss
      print(f"... 略過一段 ({type(e).__name__})", file=sys.stderr)
      continue
    if found:
      parts += found
      used += 1
  if not parts:
    print(f"EV6FIT v1 looked={looked} 沒有找到 {MIN_SPEED * 3.6:.0f} km/h 以上的轉向控制紀錄")
    return
  report(parts, used)


if __name__ == "__main__":
  main()
