#!/usr/bin/env python3
"""A guided recording of windows, mirrors, door locks and the tailgate: which bits of the car's messages follow what the driver does.
Listens only, nothing is sent to the car.

The web server keeps the plan in PLAN. While it is fresh and the car is on, manager runs this process. Each movement is made three times there
and back, so that a bit that follows by chance drops out. Only bits that changed are kept: no pictures, no place, no number of the car.
"""
import os
from pathlib import Path
import time

from openpilot.selfdrive.carrot.parking_record import clock, read, write

PLAN = Path('/dev/shm/body-record.json')
STATE = Path('/dev/shm/body-record-state.json')
FILES = Path('/data/carrot/body-record')
RESULTS = 'results.json'
ITEMS = ('window_fl', 'window_fr', 'window_rl', 'window_rr', 'mirrors', 'locks', 'tailgate')
TIMES = 3              # there and back
LONGEST = 30 * 60.     # s, then it ends by itself
QUIET = 5.             # s at the start when nothing is touched: what changes then is not ours
SETTLE = 1.            # s after "done", the car may tell it late
SAVING = 20.           # s to save after the end
STATE_AGE = 3.
BURST, BURST_TIME = 16, 5.  # more changes of one bit than this are a counter or a sensor
MOST = 400
KEPT = 60              # changes of one bit in the saved file, others have nothing to do with the movements
SHOWN = 6


def number(value):
  return type(value) in (int, float)


def running(plan, now):
  start, end = plan.get('start'), plan.get('end')
  return number(start) and 0 <= now - start < LONGEST and (end is None or now < end)


def unsaved(plan, state, now):
  """After the end, until the process has saved."""
  return number(plan.get('start')) and number(plan.get('end')) and 0 <= now - plan['end'] < SAVING and state.get('saved') != plan['start']


def wanted():
  """For manager: whether a recording was asked for."""
  if not PLAN.exists():
    return False
  plan, now = read(PLAN), clock()
  return running(plan, now) or unsaved(plan, read(STATE), now)


class Watcher:
  """Every change of the bits that are usually still."""
  def __init__(self):
    self.last, self.noisy, self.changes, self.burst = {}, {}, {}, {}

  def feed(self, t, bus, address, data, quiet=False):
    key, value = (bus, address, len(data)), int.from_bytes(data, 'little')
    before = self.last.get(key)
    self.last[key] = value
    if before is None:
      return
    changed = (value ^ before) & ~self.noisy.get(key, 0)
    if not changed:
      return
    while changed:
      low = changed & -changed
      changed ^= low
      bit = (*key, low.bit_length() - 1)
      rows = self.changes.setdefault(bit, [])
      rows.append((t, 1 if value & low else 0))
      # Once may be somebody who began too early
      if (quiet and len(rows) > 1) or len(rows) > MOST or (len(rows) > BURST and t - rows[-BURST - 1][0] < BURST_TIME):
        self.noisy[key] = self.noisy.get(key, 0) | low
        del self.changes[bit]


def regular(rows):
  """A slow counter: every change after a whole number of the same steps. It can keep time with the driver by chance."""
  steps = [b[0] - a[0] for a, b in zip(rows, rows[1:], strict=False)]
  if len(steps) < 3 or min(steps) < .3:
    return False
  step = min(steps)
  return sum(abs(s - round(s / step) * step) < .05 for s in steps) >= .85 * len(steps)


def frame(size, bit, canfd):
  """Checksum and counter of a Hyundai/Kia message. They change whenever anything else in it does, and by themselves."""
  return canfd and (bit < 24 if size > 8 else bit < 8 or 12 <= bit < 16)


def follows(rows, windows):
  """How one bit follows the movements there (even windows) and back (odd): 'state', 'there', 'back', 'both' or None."""
  inside = [sum(start <= t < end for t, _ in rows) for start, end in windows]
  if not any(inside):
    return None
  ends = []
  for _, end in windows:
    value = 1 - rows[0][1]
    for t, v in rows:
      if t >= end:
        break
      value = v
    ends.append(value)
  there, back = ends[::2], ends[1::2]
  # The first movement may find everything already there, for example a window that was open
  if all(inside[1:]) and len(set(there)) == len(set(back)) == 1 and there[0] != back[0]:
    return 'state'
  if len(set(ends)) != 1:
    return None
  if all(inside):
    return 'both'
  if all(inside[::2]) and not any(inside[1::2]):
    return 'there'
  if all(inside[1::2]) and not any(inside[::2]):
    return 'back'
  return None


def judge(item, marks, changes):
  """What was found for one item: 'found' tells both directions apart, 'half' does not, 'none' is not in the messages of this harness."""
  own = [(m['from'], m['to']) for m in marks if m['item'] == item]
  others = {}
  for m in marks:
    if m['item'] != item:
      others.setdefault(m['item'], []).append((m['from'], m['to']))
  found, canfd = [], any(size > 8 for _, _, size, _ in changes)
  for (bus, address, size, bit), rows in changes.items():
    if frame(size, bit, canfd) or regular(rows):
      continue
    kind = follows(rows, own)
    if kind is None:
      continue
    also = sum(any(start <= t < end for t, _ in rows for start, end in windows) for windows in others.values())
    if also > 1:
      continue  # wakes up with anything
    found.append((also, kind != 'state', len(rows), {'bus': bus, 'address': address, 'size': size, 'bit': bit, 'kind': kind, 'also': also}))
  found.sort(key=lambda row: row[:3])
  kinds = {row[3]['kind'] for row in found}
  result = 'found' if 'state' in kinds or {'there', 'back'} <= kinds else 'half' if kinds else 'none'
  # The best of every kind first, so that a pair of pulses is never cut in two
  first = [next(row for row in found if row[3]['kind'] == kind) for kind in ('state', 'there', 'back', 'both') if kind in kinds]
  return {'result': result, 'signals': [row[3] for row in (first + [row for row in found if row not in first])[:SHOWN]], 'count': len(found)}


def complete(plan, now):
  """Items of which every movement is made and heard."""
  marks = plan.get('marks', [])
  return [item for item in plan.get('items', []) if sum(m['item'] == item and m['to'] <= now for m in marks) == 2 * TIMES]


def save(folder, car, plan, changes, now):
  folder = Path(folder)
  folder.mkdir(parents=True, exist_ok=True)
  known = read(folder / RESULTS)
  if known.get('car') != car:
    known = {'car': car, 'items': {}}
  name, start, marks = f"{plan['id']}.json", plan['start'], [m for m in plan['marks'] if m['to'] <= now]
  ready = complete(plan, now)
  whole = [m for m in marks if m['item'] in ready]
  for item in ready:
    known['items'][item] = {**judge(item, whole, changes), 'file': name}
  for item in plan.get('skipped', []):
    known['items'][item] = {'result': 'skipped', 'signals': [], 'count': 0}
  if ready:
    write(folder / name, {'car': car, 'marks': [{**m, 'from': round(m['from'] - start, 2), 'to': round(m['to'] - start, 2)} for m in whole],
                          'changes': {f'{bus}:{address:#x}:{size}:{bit}': [[round(t - start, 2), v] for t, v in rows]
                                      for (bus, address, size, bit), rows in changes.items() if len(rows) <= KEPT}})
  write(folder / RESULTS, known)
  used = {row.get('file') for row in known['items'].values()} | {RESULTS}
  for path in folder.glob('*.json'):  # only recordings that were made again
    if path.name not in used:
      path.unlink(missing_ok=True)


class Recorder:
  def __init__(self, car, listen, plan=PLAN, state=STATE, files=FILES):
    self.car, self.listen, self.plan_path, self.state_path, self.files = car, listen, plan, state, files
    self.plan, self.watcher, self.moved, self.done, self.stated, self.heard = read(plan), Watcher(), listen, [], 0., 0.

  def can(self, t, rows):
    self.heard = t
    for bus, address, data in rows:
      if bus < 8:  # not what the device itself sent
        self.watcher.feed(t, bus, address, data, t < self.listen + QUIET)

  def tick(self, now, parked):
    """False once everything is saved."""
    plan = read(self.plan_path)
    if plan.get('start') != self.plan.get('start'):
      self.plan, self.watcher, self.listen, self.done = plan, Watcher(), now, []
    self.plan = plan
    plan = {**plan, 'marks': [m for m in plan.get('marks', []) if m['from'] >= self.listen]}
    if not parked:
      self.moved = now
    over = not running(plan, now)
    done = complete(plan, now)
    if plan.get('start') and (over or done != self.done):
      self.done = done
      save(self.files, self.car, plan, self.watcher.changes, now)
    if over or now - self.stated >= .25:
      self.stated = now
      write(self.state_path, {'stamp': now, 'start': plan.get('start'), 'listen': self.listen, 'parked': parked, 'moved': self.moved,
                              'hears': now - self.heard < 1., 'saved': plan.get('start') if over else None})
    return not over


def main():
  import openpilot.cereal.messaging as messaging
  from openpilot.cereal import car
  from openpilot.common.params import Params
  from openpilot.common.swaglog import cloudlog
  os.nice(10)
  sock, sm = messaging.sub_sock('can', timeout=100), messaging.SubMaster(['carState'])
  name = ''
  data = Params().get('CarParams')
  if data:
    with car.CarParams.from_bytes(data) as CP:
      name = CP.carFingerprint
  recorder = Recorder(name, clock())
  while True:
    for event in messaging.drain_sock(sock, wait_for_one=True):
      recorder.can(event.logMonoTime * 1e-9, [(c.src, c.address, c.dat) for c in event.can])
    sm.update(0)
    state = sm['carState']
    parked = sm.alive['carState'] and str(state.gearShifter) == 'park' and abs(state.vEgo) < .2
    try:
      if not recorder.tick(clock(), parked):
        break
    except OSError:
      cloudlog.exception('body record: not saved')
      time.sleep(1)
  # Manager ends the process. Leaving earlier would count as a crash.
  while True:
    time.sleep(1)


if __name__ == '__main__':
  main()
