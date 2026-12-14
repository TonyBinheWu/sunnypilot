"""Count tinygrad graph work on a null target and simulate a serial USB budget."""
import json

from openpilot.selfdrive.modeld.yolo_tw_shadow import COST_MARGIN, MULTI_HEAD_MIN_MS, SHADOW_MS

from openpilot.system.camerad.cameras.nv12_info import get_nv12_info

LAYOUT = get_nv12_info(1344, 760)[:3]
PAIR = 2 * LAYOUT[0] * (LAYOUT[1] + LAYOUT[2])


def trace():
  from tinygrad import Device, Tensor, dtypes
  from tinygrad.helpers import Context, GlobalCounters, NULL_ALLOW_COPYOUT
  from openpilot.selfdrive.modeld.yolo_tw_gpu import _graph
  if Device.DEFAULT != 'NULL' or Device['NULL'].renderer.target.arch != 'gfx1200' or not NULL_ALLOW_COPYOUT:
    raise RuntimeError('use DEV=NULL:NULL:gfx1200 NULL_ALLOW_COPYOUT=1')
  pair = Tensor.empty(2, PAIR//2, dtype=dtypes.uint8).realize()
  graphs = {}
  for name, options, size in [('road', {}, 5040), ('wide', {'wide': True}, 1344), ('construction', {'construction': True}, 8400)]:
    cache = {}
    with Context(DEV='CUDA'):
      cuda = _graph(1344, 760, *LAYOUT, **options, shape_cache=cache)
      cuda(Tensor.zeros(2, PAIR//2, dtype=dtypes.uint8).contiguous().realize())
    run = _graph(1344, 760, *LAYOUT, **options, shape_cache=cache)
    for _ in range(3):
      run(pair)
    GlobalCounters.reset()
    run(pair)
    graphs[name] = dict(ops=GlobalCounters.global_ops, memory=GlobalCounters.global_mem,
                        kernels=GlobalCounters.kernel_count, readback=size*6*4)
  return graphs


def simulate(graphs, upload_mbps, primary_compute_ms, effective_tflops, memory_gbps, download_mbps, overhead_ms):
  """Sensitivity only. Rates are decimal MB/s for USB and GB/s for device memory."""
  from math import isfinite
  if not all(isfinite(x) and x > 0 for x in (upload_mbps, primary_compute_ms, effective_tflops, memory_gbps, download_mbps, overhead_ms)):
    raise ValueError('invalid scenario')
  upload = PAIR / (1000 * upload_mbps)
  primary = upload + primary_compute_ms
  remaining = SHADOW_MS - primary
  multi_head = remaining >= MULTI_HEAD_MIN_MS
  selected, costs = [], {}
  for name in ('road', 'wide', 'construction'):
    graph = graphs[name]
    gpu = max(graph['ops'] / (effective_tflops * 1e9), graph['memory'] / (memory_gbps * 1e6))
    cost = gpu + graph['readback'] / (download_mbps * 1000) + overhead_ms
    costs[name] = round(cost, 3)
    if remaining >= cost * COST_MARGIN and (name == 'road' or (multi_head and 'road' in selected)):
      selected.append(name)
      if name == 'road':
        remaining -= cost  # Wide and construction qualify for separate slots.
  return dict(upload_ms=round(upload, 3), primary_ms=round(primary, 3), head_ms=costs, eligible_separate_slots=selected)


def report(graphs):
  scenarios = {'fast': (267.96, 12, 4, 100, 200, .5), 'nominal': (213.59, 16, 2, 60, 140, .9),
               'congested': (160, 19, 1, 40, 90, 1.5)}
  return dict(graphs=graphs, upload_bytes=PAIR, work_ratio=1+graphs['wide']['ops']/graphs['road']['ops'],
              scenarios={name: simulate(graphs, *args) for name, args in scenarios.items()})


if __name__ == '__main__':
  print(json.dumps(report(trace()), indent=2))
