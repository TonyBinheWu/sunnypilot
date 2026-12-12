"""Offline fault injection. No camera, control publisher, network, Params or actual GPU operations."""
from collections import Counter
import json
from types import SimpleNamespace

from openpilot.common.driving_source import ModelTransition
from openpilot.selfdrive.modeld import sunny_runner
from openpilot.selfdrive.modeld.egpu_power_guard import PowerGuard, PowerFault
from .standby import Completion, select

SCENARIOS = ('local', 'full_load', 'unplug', 'brownout', 'late', 'drift', 'derate')
PERIOD_MS = 50
LOCAL_MS = 18
FULL_MS = 24


class FakeBus(dict):
  def __init__(self):
    super().__init__(modelV2=SimpleNamespace(actionModelSource='unknown'))
    self.valid = {'modelV2': True}
    self.logMonoTime = {'modelV2': 0}


class FakeTransport:
  """Drive the real Sunny staging, deadline and teardown path with a virtual monotonic clock."""
  def __init__(self, scenario):
    self.scenario, self.fault, self.now, self.closed = scenario, False, 0., False
    self.ppt = 90
    self.guard = PowerGuard(self.ppt, self.sample, self.read, self.lower, self.monotonic)
    model = self.runner = object.__new__(sunny_runner.SunnyModelState)
    model.process, model.usbgpu, model.connection = None, True, self
    model.shared = sunny_runner.mmap.mmap(-1, 8)
    model.dims, model.stride, model.uv_offset, model.size = (2, 1), 2, 2, 4
    model.receive = self.receive

  def monotonic(self):
    return self.now / 1000

  def close(self):
    self.closed = True

  def read(self):
    return 144 if self.fault and self.scenario == 'drift' else self.ppt

  def lower(self, ppt):
    self.ppt = ppt

  def sample(self):
    if self.fault:
      if self.scenario == 'unplug':
        raise OSError('simulated power loss')
      if self.scenario == 'brownout':
        return 11899, 5000, False
      if self.scenario == 'derate':
        return 12500, 8000, False
    return 12500, 7800, False

  def send(self, request):
    self.guard.check()

  def receive(self, timeout):
    delay = 36 if self.fault and self.scenario == 'late' else FULL_MS
    self.now += delay
    self.guard.check()
    return self.runner.shared[0]  # late reply intentionally ignores the wait timeout

  def run(self, frame, start):
    self.fault, self.now = frame >= 40, start
    buf = SimpleNamespace(data=bytes([frame]) * 4, width=2, height=1, stride=2, uv_offset=2)
    self.runner.clock = self.monotonic
    return self.runner.run(dict.fromkeys(self.runner.vision_input_names, buf), {}, {}, False)


def replay(scenario, *, concurrent=False):
  if scenario not in SCENARIOS:
    raise ValueError('unknown scenario')
  worker = None if scenario == 'local' else FakeTransport(scenario)
  transition, bus = ModelTransition(), FakeBus()
  counts, publications = Counter(), []
  failed_frame = first_local = first_notice = None
  try:
    for frame in range(100):
      start = 1000 + frame * PERIOD_MS
      if worker and not worker.closed:
        try:
          result = worker.run(frame, start)
          if result != frame:
            raise ValueError('frame mismatch')
        except (TimeoutError, PowerFault) as exc:
          failed_frame = frame
          if not concurrent:
            continue  # mirror modeld: discard this pair, use the next fresh cameras
          eof = start * 1_000_000
          local = Completion(frame, eof, eof + LOCAL_MS * 1_000_000)
          fault = None if isinstance(exc, TimeoutError) else int(worker.now * 1_000_000)
          source, published_ns = select(frame, eof, local, None, fault_ns=fault)
          published = published_ns / 1e6
          first_local = frame
        else:
          source, published = 'usbGpu', worker.now
      else:
        source, published = 'internal', start + LOCAL_MS
        if failed_frame is not None and first_local is None:
          first_local = frame
      counts[source] += 1
      publications.append(published)
      bus['modelV2'].actionModelSource = source
      bus.logMonoTime['modelV2'] = int(published * 1e6)
      if transition.update(True, bus, published / 1000) and first_notice is None:
        first_notice = frame
    return {'case': scenario, 'concurrent': concurrent, 'frames': 100, 'published': dict(counts), 'failed_frame': failed_frame, 'first_local': first_local,
                'notice': first_notice, 'last_ppt_w': worker.ppt if worker is not None else None,
                'max_publication_gap_ms': max(b-a for a, b in zip(publications, publications[1:], strict=False))}
  finally:
    if worker:
      worker.runner.close()


if __name__ == '__main__':
  print(json.dumps({'synthetic': True, 'period_ms': PERIOD_MS, 'assumed_local_ms': LOCAL_MS,
                    'assumed_external_ms': FULL_MS, 'runs': [replay(case, concurrent=mode) for mode in (False, True) for case in SCENARIOS]}, indent=2))
