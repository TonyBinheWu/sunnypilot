"""Loopback protocol benchmark with synthetic driving tensors, no camera or device access."""
from multiprocessing.connection import Connection
import socket
import os
import tempfile
import time
import numpy as np
from openpilot.selfdrive.modeld.egpu_output_slot import CAPACITY, OutputSlot, describe


def sample():
  shapes = {'plan': (1, 33, 15), 'lane_lines': (1, 4, 33, 2), 'road_edges': (1, 2, 33, 2), 'lead': (1, 3, 6, 4),
            'road_transform': (1, 6), 'wide_from_device_euler': (1, 3), 'pose': (1, 6)}
  shapes.update({k+'_stds': s for k, s in shapes.items()})
  shapes.update(meta=(1, 55), desire_pred=(1, 4, 8), desire_state=(1, 8), lane_lines_prob=(1, 4), lead_prob=(1, 3), action=(1, 2))
  rng = np.random.default_rng(14)
  return {k: rng.standard_normal(v, dtype=np.float32) for k,v in shapes.items()}


def benchmark(iterations=240):
  from multiprocessing import get_context
  import queue
  from threading import Thread
  if os.name != 'posix':
    raise RuntimeError('Use the target POSIX socket and descriptor semantics')
  source = sample()
  control = ({k: np.eye(3, dtype=np.float32) for k in ('img', 'big_img')}, {'desire_pulse':np.zeros(8), 'traffic_convention':np.zeros(2)})
  totals = [[], []]
  for use_slot in (False, True, True, False):
    with tempfile.TemporaryFile() as fd:
      fd.truncate(CAPACITY)
      a,b = socket.socketpair()
      parent, child = Connection(a.detach()), Connection(b.detach())
      def handle():
        parent.close()
        writer = OutputSlot(fd.fileno(), describe(source), writer=True) if use_slot else None
        for index in range(iterations+20):
          child.recv()
          source['action'][0,0] = index
          child.send((True, writer.send(source) if use_slot else source))
        child.close()
      worker = get_context('fork').Process(target=handle)
      worker.start()
      child.close()
      reader = OutputSlot(fd.fileno(), describe(source), writer=False) if use_slot else None
      replies = queue.SimpleQueue()
      def rx():
        for _ in range(iterations+20):
          replies.put(parent.recv())
      thread = Thread(target=rx, daemon=True)
      thread.start()
      try:
        for index in range(iterations+20):
          start = time.perf_counter_ns()
          parent.send(control)
          ok, msg = replies.get(timeout=2)
          result = reader.receive(msg) if use_slot else msg
          elapsed = (time.perf_counter_ns()-start)/1e3
          source['action'][0,0] = index
          if not ok or result.keys() != source.keys() or any(result[k].tobytes()!=v.tobytes() for k,v in source.items()):
            raise AssertionError('Output mismatch')
          if index >= 20:
            totals[use_slot].append(elapsed)
      finally:
        thread.join(1)
        parent.close()
        worker.join(1)
        if worker.is_alive():
          worker.kill()
          worker.join()
        if reader:
          reader.close()
      if worker.exitcode != 0:
        raise RuntimeError('Worker failed')
  print('bytes',sum(x.nbytes for x in source.values()))
  for label, values in zip(('pipe', 'slot'), totals, strict=True):
    print(label,len(values),'p50/p95/p99 us',np.percentile(values,[50,95,99]).round(1))


if __name__ == '__main__':
  benchmark()
