"""Read-only terminal monitor or post-drive event export."""
import csv
import gzip
import sys
import time
from pathlib import Path

from approach import Approach
from decoder import CORNERS, HEADER, Events, decode


def export(root):
  files = sorted(root.glob('ev6_v2_*.csv.gz'))
  if not files:
    raise SystemExit('No V2 files')
  def rows():
    for path in files:
      with gzip.open(path, 'rt') as stream:
        yield from csv.DictReader(stream)
  times = sorted(int(r['mono_ns']) for r in rows() if r['event'])
  # Only export a single boot per folder, since monotonic clocks reset.
  with (root / 'windows.csv').open('w', newline='') as out, (root / 'approach.csv').open('w', newline='') as report:
    approach = Approach(report)
    writer = csv.DictWriter(out, fieldnames=HEADER)
    writer.writeheader()
    from bisect import bisect_left
    for row in rows():
      approach.observe(row)
      t = int(row['mono_ns'])
      i = bisect_left(times, t-5_000_000_000)
      if i < len(times) and times[i] <= t+5_000_000_000:
        writer.writerow(row)
  print(len(times), 'event markers, +/-5s when available')


def live():
  from openpilot.cereal import messaging
  sock = messaging.sub_sock('can', timeout=500)
  last = 0.
  latest = {}
  tracker = Events()
  note = ''
  while True:
    event = messaging.recv_one(sock)
    now = time.monotonic()
    if event is not None and event.valid:
      for frame in event.can:
        if frame.src != 1 or frame.address not in CORNERS:
          continue
        for r in decode(1, frame.address, frame.dat):
          key = frame.address, r.get('slot')
          if r.get('quality'):
            latest[key] = now, r
            marker = tracker.update(event.logMonoTime, frame.address, r)
            if marker:
              note = f"Last {marker} ID {r['object_id']}"
          else:
            latest.pop(key, None)
    if now-last > .25:
      last = now
      print('\033[2J\033[HExperimental X hypotheses (m), NOT rear alerts', note)
      print(' CAN  S  ID    X      Y     Vx    S13    S14    Offset  Flag  DirX')
      for (a,s),(ts,r) in sorted(latest.items()):
        if now-ts < .3:
          print(f'{a:04x}  {s} {r["object_id"]:3}', *(f'{r[k]:6.2f}' for k in
                ('x_m','y_m','vx_mps','signed13_m','signed14_m','offset_m','flag','direction_m')), flush=True)


if __name__ == '__main__':
  if len(sys.argv) == 2:
    export(Path(sys.argv[1]))
  else:
    live()
