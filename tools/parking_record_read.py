#!/usr/bin/env python3
"""Read a recording of the car's parking assistant: python tools/parking_record_read.py --out <folder> <rlog> [<rlog> ...]

Prints the marked steps and, for each, the CAN bytes that changed there but not while the car only stood before. Writes the pictures to --out.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from openpilot.tools.lib.logreader import LogReader


def spans(marks, end):
  """(step, result, from, to) in seconds."""
  found, open_step = [], None
  for mark in sorted(marks, key=lambda m: m['t']):
    if mark['result'] == 'running':
      open_step = mark
    elif open_step is not None and open_step['step'] == mark['step']:
      found.append((mark['step'], mark['result'], open_step['t'], mark['t']))
      open_step = None
    else:
      found.append((mark['step'], mark['result'], mark['t'], mark['t']))
  if open_step is not None:
    found.append((open_step['step'], 'running', open_step['t'], end))
  return found


def changing(frames):
  """Bytes with more than one value, without checksum and counter of CAN-FD (0 to 2)."""
  size = min(map(len, frames))
  return {i for i in range(3 if size > 8 else 0, size) if len({f[i] for f in frames}) > 1}


def main():
  parser = argparse.ArgumentParser()
  parser.add_argument('--out', type=Path)
  parser.add_argument('logs', nargs='+')
  args = parser.parse_args()
  plan, can, pictures, end = {}, defaultdict(list), 0, 0.
  if args.out:
    args.out.mkdir(parents=True, exist_ok=True)
  for log in args.logs:
    for msg in LogReader(log):
      kind, end = msg.which(), max(end, msg.logMonoTime / 1e9)
      if kind == 'can':
        for c in msg.can:
          if c.src < 128:
            can[c.src, c.address].append((msg.logMonoTime / 1e9, bytes(c.dat)))
      elif kind == 'parkingRecord':
        record = msg.parkingRecord
        if record.info:
          plan = json.loads(record.info).get('plan') or plan
        elif record.camera in ('road', 'wide'):
          pictures += 1
          if args.out:
            (args.out / f'{record.timestampEof / 1e9:.2f}-{record.camera}.jpg').write_bytes(record.jpeg)
  marks = plan.get('marks', [])
  print(f'{pictures} pictures, {len(marks)} marks')
  first = min((m['t'] for m in marks), default=end)
  still = {k: changing(f) for k, v in can.items() if (f := [d for t, d in v if t < first])}
  for step, result, t0, t1 in spans(marks, end):
    print(f'\n{step}: {result}, {t0:.1f} to {t1:.1f} s')
    for (bus, address), rows in sorted(can.items()):
      frames = [d for t, d in rows if t0 <= t <= t1]
      if frames and (new := changing(frames) - still.get((bus, address), set())):
        print(f'  bus {bus} 0x{address:x}: bytes {sorted(new)}')


if __name__ == '__main__':
  main()
