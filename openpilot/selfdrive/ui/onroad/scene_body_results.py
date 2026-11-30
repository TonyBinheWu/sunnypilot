"""Fresh body labels for the exact observations already published by the camera worker."""
from collections import OrderedDict
from dataclasses import dataclass
import json
from pathlib import Path
from threading import Lock
import time

from openpilot.selfdrive.ui.onroad.scene_occupancy import camera_clock
from openpilot.selfdrive.ui.onroad.scene_van import MAX_CROPS, VanClassifier, candidates, is_van

PACKET = Path('/dev/shm/driving-scene-bodies.json')
FAMILIES = frozenset(('car', 'truck', 'bus', 'van'))
MAX_AGE = .65


def exposure(frame):
  return (frame.name, frame.frame, frame.boot_eof, round(frame.stamp*1e9))


def fresh(key, now, boot):
  return 0 <= now - key[3]*1e-9 < MAX_AGE and 0 <= boot - key[2]*1e-9 < MAX_AGE


def merge_counts(first, second):
  result = dict(first)
  # Without positions, two lenses cannot establish distinct vehicle identities.
  separate = True
  if ('van' in first or 'van' in second) and FAMILIES.intersection(first) and FAMILIES.intersection(second):
    separate = False
    chosen = max((first, second), key=lambda counts: (sum(counts.get(k, 0) for k in FAMILIES), counts.get('van', 0)))
    result = {k: v for k, v in result.items() if k not in FAMILIES}
    result.update({k: v for k, v in chosen.items() if k in FAMILIES})
  for kind, count in second.items():
    if separate or kind not in FAMILIES:
      result[kind] = max(count, result.get(kind, 0))
  return result


class BodyResults:
  def __init__(self, path):
    self.path = path
    self.accepted = OrderedDict()

  def add(self, key, index):
    now, boot = time.monotonic(), camera_clock()
    if not fresh(key, now, boot):
      return
    self.accepted = OrderedDict((k, rows) for k, rows in self.accepted.items() if fresh(k, now, boot))
    self.accepted.setdefault(key, []).append(index)
    while len(self.accepted) > 6:
      self.accepted.popitem(last=False)
    temporary = self.path.with_suffix('.tmp')
    temporary.write_text(json.dumps([[k, v] for k, v in self.accepted.items()]))
    temporary.replace(self.path)


def apply_results(packet, now, boot, path=None):
  # Only the worker writes the sidecar. This read can refine the current UI
  # packet, or its still-visible previousPair, without ever replacing either.
  refs = packet.get('bodyRefs')
  if not refs:
    return ()
  path = PACKET if path is None else path
  try:
    with path.open('rb') as file:
      rows = json.loads(file.read(2048))
    positives = {tuple(key): set(indices[:MAX_CROPS]) for key, indices in rows[:6] if len(key) == 4 and fresh(key, now, boot)}
    groups = [dict(group) for group in packet['bodyCounts']]
    objects = list(packet['objects'])
    applied = []
    for n, (key, slots) in enumerate(refs):
      # Exact lens, frame, BOOTTIME EOF and monotonic stamp. A repeated frame
      # number, an old result after suspend, or a new lens cannot reuse a score.
      if packet['sources'].get(key[0]) != list(key[1:3]):
        continue
      accepted = positives.get(tuple(key), set())
      for index, target in slots:
        if index not in accepted:
          continue
        if type(target) is int and 0 <= target < len(objects) and objects[target][0] in FAMILIES:
          objects[target] = ('van', *objects[target][1:])
          applied.append((tuple(key), index))
        elif isinstance(target, str) and target in FAMILIES and target != 'van' and groups[n].get(target, 0):
          groups[n][target] -= 1
          if not groups[n][target]:
            del groups[n][target]
          groups[n]['van'] = groups[n].get('van', 0) + 1
          applied.append((tuple(key), index))
    if applied:
      packet['objects'] = objects
      packet['unplaced'] = merge_counts(groups[0], groups[1]) if len(groups) == 2 else groups[0]
    return applied
  except (OSError, ValueError, TypeError, KeyError, IndexError):
    return ()


@dataclass
class BodyWork:
  key: tuple
  pixels: object
  tasks: list


class AsyncBodies(VanClassifier):
  """One inference at a time, with at most one pending exposure per lens."""
  def __init__(self, path=None):
    super().__init__()
    self.results = BodyResults(PACKET if path is None else path)
    self.lock = Lock()
    self.waiting = OrderedDict()
    self.active = False

  def refine(self, frame, detections, unscored=None):
    pixels = frame.source
    if (self.disabled or pixels is None or (pixels.frame, pixels.eof) != (frame.frame, frame.boot_eof)
        or frame.name not in ('road', 'wide')):
      return detections
    key = exposure(frame)
    if not fresh(key, time.monotonic(), camera_clock()):
      return detections
    ranked = candidates((pixels.height, pixels.width), detections)
    if not ranked:
      return detections
    pos = self.next_index.get(frame.name, 0) % len(ranked)
    selected = (ranked[pos:] + ranked[:pos])[:MAX_CROPS]
    self.next_index[frame.name] = (pos+1) % len(ranked)
    tasks = [(i, bounds, detections[i][0], tuple(detections[i][1])) for _, i, bounds in selected]
    frame.body_slots = {i: None for i, *_ in tasks}
    with self.lock:
      self.waiting[frame.name] = BodyWork(key, pixels, tasks)
      if not self.active:
        self.active = True
        self.pending = self.pool.submit(self._work)
    return detections

  def _work(self):
    while True:
      with self.lock:
        if not self.waiting:
          self.active = False
          return
        name, work = self.waiting.popitem(last=False)
        if self.disabled or not fresh(work.key, time.monotonic(), camera_clock()):
          continue
        index, bounds, kind, box = work.tasks.pop(0)
        if work.tasks:
          self.waiting[name] = work
      score = self._score_once(work.pixels, bounds)
      if not self.disabled and is_van(kind, score, box):
        try:
          self.results.add(work.key, index)
        except OSError:
          # The base scene remains available if tmpfs is temporarily unavailable.
          pass
