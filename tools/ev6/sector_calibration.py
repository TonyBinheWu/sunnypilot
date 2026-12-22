"""Audit one drive of ordered rlogs with python -m tools.ev6.sector_calibration --side L ..."""
import argparse
import csv
import struct
import sys

import numpy as np

from openpilot.system.manager.ev6_research.radar_interface import BASES, scan_v2
from openpilot.system.manager.ev6_research.sector_geometry import PITCH_M, SPLIT, STEP_DEG


def cycles(frames, side):
  """Only complete sweeps, with recent measured wheel speeds on bus 0."""
  base = BASES[("L", "R").index(side)]
  groups = {}
  wheel_time = last = -1
  for t, bus, addr, data in frames:
    if t < last:
      raise ValueError("Supply a single drive in chronological order")
    last = t
    if bus == 0 and addr == 0xa0 and len(data) == 24:
      speeds = struct.unpack_from("<4H", data, 8)
      speed = sum(speeds) / (4*32*3.6)
      wheel_time = t if max(speeds) < 300*32 and max(speeds)-min(speeds) <= 10*32 else -1
    elif bus == 1 and base <= addr < base+8 and len(data) == 32:
      groups[addr-base] = t, scan_v2(data)
      if len(groups) == 8 and t-min(u for u, _ in groups.values()) <= 25_000_000:
        if wheel_time >= 0 and t-wheel_time < 100_000_000:
          yield t, speed, [r for k in range(8) for r in groups[k][1]]
        groups.clear()


def audit(rows):
  """Modes of range change per metre and of lateral-profile shift. FLAG 1 only."""
  if len(rows) < 5:
    return
  times, speeds, scans = zip(*rows, strict=True)
  t = np.asarray(times, dtype=np.int64)
  v = np.asarray(speeds)
  z = np.asarray(scans)
  r = z[:, :, 0]
  valid = (r > 100) & (r < 6000) & (z[:, :, 1] != 13) & (z[:, :, 2] == 1)
  dt = np.diff(t) / 1e9
  good = (v[:-1] > 6) & (v[1:] > 6) & (abs(dt-.05) < .019)
  # The CAN arrival time jitters. These scans run at 20 Hz.
  travel = .025 * (v[:-1]+v[1:])
  edges = np.linspace(-1.5, 1.5, 601)
  kernel = np.exp(-.5*(np.arange(-12, 13)/3)**2)
  for j in range(SPLIT, 56):
    mask = good & valid[:-1, j] & valid[1:, j]
    ratio = (r[:-1, j]-r[1:, j])[mask] / (100*travel[mask])
    counts = np.histogram(ratio, edges)[0]
    if counts.sum() >= 20:
      peak = np.argmax(np.convolve(counts, kernel, mode="same"))
      expected = np.sin(np.deg2rad((j+.5-SPLIT)*STEP_DEG))
      yield "fan", j, int(counts.sum()), round((edges[peak]+edges[peak+1])/2, 5), round(expected, 5)

  # A lateral profile seen again after travel should move toward lower indices.
  # Count near-identical returns at all possible shifts, including the opposite sign.
  shifts = np.arange(1-SPLIT, SPLIT)
  bins = np.arange(1, 5)*PITCH_M
  votes = np.zeros((len(bins), len(shifts)), dtype=int)
  for lag in range(1, 9):
    eligible = (v[:-lag] > 3) & (v[lag:] > 3) & (abs((t[lag:]-t[:-lag])/1e9-lag*.05) < .02)
    displacement = (v[lag:]+v[:-lag]) * (.025*lag)
    for i, target in enumerate(bins):
      ix = np.flatnonzero(eligible & (abs(displacement-target) < .2))
      for batch in range(0, len(ix), 512):
        a = ix[batch:batch+512]
        b = a+lag
        mask = valid[a, :SPLIT, None] & valid[b, None, :SPLIT]
        close = np.abs(r[a, :SPLIT, None]-r[b, None, :SPLIT]) <= 1
        _, before, after = np.nonzero(mask & close)
        votes[i] += np.bincount(before-after+SPLIT-1, minlength=len(shifts))
  for distance, counts in zip(bins, votes, strict=True):
    if counts.sum() >= 20 and np.sum(counts == counts.max()) == 1:
      yield "strip", distance, int(counts.sum()), int(shifts[counts.argmax()]), int(distance/PITCH_M)


if __name__ == "__main__":
  from openpilot.tools.lib.logreader import LogReader
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--side", choices=("L", "R"), required=True)
  parser.add_argument("logs", nargs="+")
  args = parser.parse_args()
  frames = ((e.logMonoTime, f.src, f.address, bytes(f.dat)) for path in args.logs for e in LogReader(path)
            if e.valid and e.which() == "can" for f in e.can)
  writer = csv.writer(sys.stdout)
  writer.writerow(["model", "slot_or_travel_m", "votes", "observed_mode", "hypothesis"])
  writer.writerows(audit(list(cycles(frames, args.side))))
