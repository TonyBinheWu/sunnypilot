"""Post-drive screening only. Keep unknown data out of the vehicle tracks."""
import csv
from collections import defaultdict, deque

from decoder import PROBES

IDS = PROBES | set(range(0x2bb, 0x2bf))


class Approach:
  def __init__(self, out):
    self.history = defaultdict(deque)
    self.bcw = deque()
    self.writer = csv.writer(out)
    self.writer.writerow('mono_ns,event,object_id,side_bcw_seen_5s,id,slot,bits,scale,n,first_m,last_m,falling_candidate'.split(','))

  def observe(self, r):
    t, addr = int(r['mono_ns']), int(r['id'], 16)
    cutoff = t - 5_000_000_000
    if addr == 0x1ba and r['left'] and r['right']:
      self.bcw.append((t, r['left'], r['right']))
      while self.bcw and self.bcw[0][0] < cutoff:
        self.bcw.popleft()
    if addr in IDS and r['slot'] != '2' and len(r['hex']) == 64:
      payload = bytes.fromhex(r['hex'])
      for slot, start in enumerate((8, 24), 1):
        buf = self.history[addr, slot]
        buf.append((t, int.from_bytes(payload[start:start+2], 'little')))
        while buf and buf[0][0] < cutoff:
          buf.popleft()
    if not r['event'].startswith('SIDE_ENTRY_'):
      return
    side = 1 if r['event'].endswith('_L') else 2
    states = [v[side] for v in self.bcw if cutoff <= v[0] <= t and v[side] in ('0', '1', '2')]
    seen = int(any(v != '0' for v in states)) if states else ''
    for addr in sorted(IDS):
      for slot in (1, 2):
        for width, scale in ((11, 10), (13, 20)):
          mask = (1 << width)-1
          samples = [(ts, value & mask) for ts, value in self.history[addr, slot] if cutoff <= ts <= t]
          # Last uninterrupted nonzero run before a possible handoff.
          run = []
          for ts, value in reversed(samples):
            if not 0 < value < mask:
              if run:
                break
              continue
            if (not run and t-ts > 1_000_000_000) or (run and run[-1][0]-ts > 150_000_000):
              break
            run.append((ts, value))
          x = [v for _, v in reversed(run)]
          falling = (len(x) >= 10 and run[0][0]-run[-1][0] >= 400_000_000 and
                     x[0]-x[-1] >= 2*scale and x[-1] <= 6*scale and
                     sum(a >= b for a, b in zip(x, x[1:])) >= .8*(len(x)-1) and
                     max(abs(a-b) for a, b in zip(x, x[1:])) <= 3*scale)
          self.writer.writerow([t, r['event'], r['object_id'], seen, hex(addr), slot, width, 1/scale,
                                len(x), x[0]/scale if x else '', x[-1]/scale if x else '', int(falling)])
