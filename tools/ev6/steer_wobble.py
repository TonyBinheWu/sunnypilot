#!/usr/bin/env python3
"""Where does wobble on straight fast roads come from? Reads the drives on the device, prints a short table to paste.

Run with the car off:  cd /data/openpilot && PYTHONPATH=. python3 tools/ev6/steer_wobble.py
Prints no position, date or route name. Rows are newest first.
"""
import argparse
import os
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from steer_fit import MIN_SPEED, fast_enough, pieces, rows

BANDS = [(0.08, 0.2), (0.2, 0.4), (0.4, 0.8), (0.8, 1.5), (1.5, 3.0)]


def spectra(signals, window=1000):
  """Averaged cross spectra of the given signals, 10 s windows with half overlap, scaled to variance per bin."""
  taper = np.hanning(window)
  scale = 2 / (taper ** 2).sum() / window
  total, count = 0, 0
  for start in range(0, len(signals[0]) - window + 1, window // 2):
    block = np.array([s[start:start + window] for s in signals])
    ramp = np.linspace(0, 1, window)
    block = block - block[:, :50].mean(axis=1)[:, None] * (1 - ramp) - block[:, -50:].mean(axis=1)[:, None] * ramp
    f = np.fft.rfft((block - block.mean(axis=1)[:, None]) * taper)
    total = total + np.einsum("if,jf->ijf", f, f.conj()) * scale
    count += 1
  return np.fft.rfftfreq(window, 0.01), (total / count if count else None), count


def describe(parts, lo, hi):
  wanted = []
  for s in parts:
    v, angle, torque, driver, target, actual = s[:, 0], s[:, 1], s[:, 2], s[:, 3], s[:, 5], s[:, 6]
    inside = (v >= lo) & (v < hi)
    if inside.sum() < 1000 or not inside.any():
      continue
    a, b = np.flatnonzero(inside)[[0, -1]]
    piece = slice(a, b + 1)
    scale = -np.degrees(15.25 * 2.9) * (1 + 0.00085 * v ** 2)
    wanted.append([x[piece] for x in (angle, angle + (target - actual) * scale, torque, driver / 100)])
  total, windows = 0, 0
  for signals in wanted:
    f, s, n = spectra(signals)
    if n:
      total, windows = total + s * n, windows + n
  if not windows:
    return None
  s = total / windows
  use = (f >= 0.08) & (f < 3)
  peak = f[use][s[0, 0].real[use].argmax()]
  at = np.abs(f - peak) <= 0.1
  cross = s[1, 0][at].sum()
  coherence = abs(cross) ** 2 / max((s[1, 1].real[at].sum() * s[0, 0].real[at].sum()), 1e-12)
  lag = np.angle(cross) / (2 * np.pi * peak)
  text = " ".join(f"{np.sqrt(s[0, 0].real[(f >= a) & (f < b)].sum()):.2f}/{np.sqrt(s[1, 1].real[(f >= a) & (f < b)].sum()):.2f}"
                  f"/{100 * np.sqrt(s[2, 2].real[(f >= a) & (f < b)].sum()):.1f}" for a, b in BANDS)
  return f"s={windows * 5} peak={peak:.1f}Hz coh={coherence:.2f} lag={lag:+.2f}s | {text}"


def version(path):
  import zstandard
  from openpilot.cereal import log
  data = path.read_bytes()
  if data[:4] == b"\x28\xb5\x2f\xfd":
    data = zstandard.ZstdDecompressor().stream_reader(data, read_across_frames=True).read(4_000_000)
  try:
    for e in log.Event.read_multiple_bytes(data):
      if e.which() == "initData":
        return f"{e.initData.gitBranch[:14]}@{e.initData.gitCommit[:7]}"
  except Exception:  # the cut end of the data
    pass
  return "?"


def main():
  parser = argparse.ArgumentParser()
  parser.add_argument("root", nargs="?")
  parser.add_argument("--segments", type=int, default=60)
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
  groups, order, used, looked = {}, [], 0, 0
  for folder in sorted((p for p in Path(args.root).iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True):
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
      name = version(full[0]) if found else ""
    except Exception as e:
      print(f"... 略過一段 ({type(e).__name__}: {str(e)[:80]})", file=sys.stderr)
      continue
    if found:
      used += 1
      if name not in groups:
        order.append(name)
      groups.setdefault(name, []).extend(found)
  print(f"EV6WOBBLE v1 segments={used} from {MIN_SPEED * 3.6:.0f} km/h")
  print("angle/target/torque% in " + " ".join(f"{a}-{b}" for a, b in BANDS) + " Hz")
  for name in order:
    print(name)
    for lo, hi in ((15, 19), (19, 23.5), (23.5, 28), (28, 31), (31, 40)):
      line = describe(groups[name], lo, hi)
      if line:
        print(f" {lo * 3.6:.0f}-{hi * 3.6:.0f} {line}")


if __name__ == "__main__":
  main()
