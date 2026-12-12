"""Desktop-only CPU/CPU or CPU/CUDA replay. No vehicle, live camera or control publisher."""
import argparse
from collections import Counter
from contextlib import ExitStack
import hashlib
import json
import multiprocessing as mp
from multiprocessing.shared_memory import SharedMemory
import os
from pathlib import Path
import queue
import tempfile
import threading
import time
from types import SimpleNamespace

import numpy as np

from openpilot.selfdrive.modeld.paired_sunny import PERIOD_NS, PairedSunny
from openpilot.selfdrive.modeld.sunny_runner import SunnyModelState, read_responses
from .log_report import distribution

GRAPH = Path(__file__).resolve().parents[2] / 'openpilot/selfdrive/modeld/models/driving_supercombo.onnx'
DIGEST = 'f73a9e535523d5e9acb9e642c64e33d631825dc8ba74123757d107cedd047bb5'
SIZE = 6 * 128 * 256
CASES = ('local', 'paired', 'disconnect', 'late', 'brownout')


def cuda_evidence(profile):
  operators = Counter()
  for event in profile:
    if event.get('cat') != 'Node':
      continue
    args = event.get('args', {})
    if args.get('provider') == 'CUDAExecutionProvider':
      operators[args.get('op_name', '')] += 1
  if not any('Conv' in kind for kind in operators):
    raise RuntimeError('no CUDA convolution recorded in warmup')
  return sum(operators.values())


class History:
  """One five-frame image ring and a strided four-phase feature history."""
  def __init__(self):
    self.images = np.zeros((5, 2, SIZE), np.uint8)
    self.history = np.zeros((4, 24, 512), np.float16)
    self.index = 0

  def load(self, data, inputs):
    slot = self.index % 5
    self.images[slot].flat = data
    for i, key in enumerate(('img', 'big_img')):
      pair = inputs[key].reshape(2, -1)
      pair[0] = self.images[(slot + 1) % 5, i]
      pair[1] = self.images[slot, i]
    inputs['features_buffer'][0] = self.history[self.index % 4]

  def advance(self, features):
    row = self.history[self.index % 4]
    row[:-1] = row[1:]
    row[-1] = features
    self.index += 1


def worker(shared_name, pipe, fault, inject_at, backend):
  import onnxruntime as ort
  memory = SharedMemory(name=shared_name)
  try:
    graph = GRAPH.read_bytes()
    if hashlib.sha256(graph).hexdigest() != DIGEST:
      raise ValueError('benchmark only supports the pinned graph and output layout')
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    options.add_session_config_entry('session.intra_op.allow_spinning', '0')
    cuda = backend == 'cuda'
    providers = ['CPUExecutionProvider']
    if cuda:
      if 'CUDAExecutionProvider' not in ort.get_available_providers():
        raise RuntimeError('install a CUDA-enabled onnxruntime in an isolated test environment')
      if os.name == 'nt':
        ort.preload_dlls(directory=os.environ.get('CARROT_BENCH_DLL_DIRECTORY'))
      providers.insert(0, ('CUDAExecutionProvider', {'cudnn_conv_algo_search': 'HEURISTIC'}))
    with tempfile.TemporaryDirectory() as directory:
      if cuda:
        options.enable_profiling = True
        options.profile_file_prefix = str(Path(directory) / 'warmup')
      session = ort.InferenceSession(graph, options, providers=providers)
      session.disable_fallback()
      if session.get_providers()[0] != ('CUDAExecutionProvider' if cuda else 'CPUExecutionProvider'):
        raise RuntimeError('requested execution provider unavailable')
      inputs = {item.name: np.zeros(item.shape, np.uint8 if 'img' in item.name else np.float16) for item in session.get_inputs()}
      inputs['traffic_convention'][0, 0] = 1
      inputs['action_t'][:] = .2
      output_buf = np.empty((1, 2576), np.float16)
      binding = session.io_binding()
      dynamic = ('img', 'big_img', 'features_buffer')
      device_inputs = {}
      for key, value in inputs.items():
        if cuda and key in dynamic:
          device_inputs[key] = ort.OrtValue.ortvalue_from_numpy(value, 'cuda', 0)
          binding.bind_ortvalue_input(key, device_inputs[key])
        else:
          binding.bind_cpu_input(key, value)
      binding.bind_output('outputs', 'cpu', 0, np.float16, output_buf.shape, output_buf.ctypes.data)

      def infer():
        # A CPU binding may stage a CUDA copy only at bind time. Update the
        # exact GPU allocations every frame, including the recurrent state.
        for key, target in device_inputs.items():
          target.update_inplace(inputs[key])
        session.run_with_iobinding(binding)

      try:
        for key in (*dynamic, None):
          for name in dynamic:
            inputs[name].fill((.125 if name == 'features_buffer' else 127) if name == key else 0)
          infer()
          reference = session.run(None, inputs)[0]
          if not np.allclose(reference, output_buf, atol=.001, rtol=.001):
            raise RuntimeError(f'bound input did not produce the reference output for {key}')
      finally:
        profile = session.end_profiling() if cuda else None
      nodes = cuda_evidence(json.loads(Path(profile).read_bytes())) if cuda else 0
    history = History()
    pipe.send((True, {'backend': backend, 'cuda_warmup_nodes': nodes}))
    while True:
      request = pipe.recv()
      if request is None:
        break
      _, token, _, _ = request
      if token[0] == inject_at:
        if fault == 'disconnect':
          break
        if fault == 'late':
          time.sleep(.06)
      started = time.monotonic_ns()
      history.load(np.frombuffer(memory.buf, np.uint8, 2 * SIZE), inputs)
      infer()
      result = output_buf[0]
      if result.shape != (2576,) or not np.isfinite(result).all():
        raise ValueError('invalid graph output')
      # This output layout is tied to the exact graph SHA. Never unpickle ONNX metadata.
      history.advance(result[1064:1576])
      output = {'plan': result[1576:2566].copy(), 'elapsed': time.monotonic_ns() - started,
                'frame': int(inputs['img'][0, 6, 0, 0]), 'wide': int(inputs['big_img'][0, 6, 0, 0])}
      pipe.send((True, (token, output)))
  except (EOFError, BrokenPipeError):
    pass
  except Exception as exc:
    pipe.send((False, str(exc)))
  finally:
    pipe.close()
    memory.close()


class BenchWorker(SunnyModelState):
  def __init__(self, stack, memory, scenario, inject_at, *, external=False, owner=None, backend='cpu'):
    ctx = mp.get_context('spawn')
    self.usbgpu, self.image_owner, self.views = external, owner, {}
    self.shared, self.size = memory.buf, SIZE
    self.dims, self.stride, self.uv_offset = (512, 256), 512, 512 * 256
    self.connection, peer = ctx.Pipe()
    self.responses = queue.SimpleQueue()
    self.process = ctx.Process(target=worker, args=(memory.name, peer, scenario, inject_at, backend), daemon=True)
    self.process.start()
    peer.close()
    stack.callback(self.join)
    self.reader = threading.Thread(target=read_responses, args=(self.connection, self.responses, external), daemon=True)
    self.reader.start()
    self.closed = False
    self.ready = self.receive(60)
    if self.ready['backend'] != backend:
      raise RuntimeError('worker not ready')

  def close(self):
    if not self.closed:
      self.closed = True
      if self.process.is_alive():
        self.process.kill()

  def join(self):
    self.close()
    self.process.join(timeout=3)
    self.connection.close()
    self.reader.join(timeout=1)
    if self.process.is_alive() or self.reader.is_alive():
      raise RuntimeError('worker failed to retire')
    self.process.close()


def run(case, frames=60, backend='cpu', *, cadence=None):
  if backend not in ('cpu', 'cuda') or case not in CASES or not 10 <= frames <= 1000:
    raise ValueError('invalid benchmark settings')
  fault = frames // 2
  with ExitStack() as stack:
    memory = SharedMemory(create=True, size=2 * SIZE)
    stack.callback(memory.unlink)
    stack.callback(memory.close)
    big = None if case == 'local' else BenchWorker(stack, memory, case, fault, external=True, backend=backend)
    lite = BenchWorker(stack, memory, 'local', fault, owner=big)
    pair = PairedSunny(lite, big) if big else None
    if pair:
      stack.callback(pair.close)
    published, latency, compute, sources, ages = [], [], [], [], []
    first_local = reason = retired_at = stopped = None
    reserve_frames = pending_frames = 0
    schedule = time.monotonic_ns()
    for frame in range(frames):
      def buffer(byte):
        return SimpleNamespace(width=512, height=256, stride=512, uv_offset=512 * 256, data=bytes([byte]) * SIZE)
      buffers = {'img': buffer(frame % 256), 'big_img': buffer(255 - frame % 256)}
      dispatch = cadence[frame][0] if cadence is not None else PERIOD_NS * frame
      remaining = schedule + dispatch - time.monotonic_ns()
      if remaining > 0:
        time.sleep(remaining / 1e9)
      ready = time.monotonic_ns()
      if cadence is None:
        meta = wide = SimpleNamespace(frame_id=frame, timestamp_sof=ready-1_000_000, timestamp_eof=ready)
      else:
        _, sof, eof, wide_sof, wide_eof = cadence[frame]
        meta = SimpleNamespace(frame_id=frame, timestamp_sof=schedule+sof, timestamp_eof=schedule+eof)
        wide = SimpleNamespace(frame_id=frame, timestamp_sof=schedule+wide_sof, timestamp_eof=schedule+wide_eof)
      def veto():
        from openpilot.selfdrive.modeld.egpu_power_guard import bridge_power_uw
        bridge_power_uw(11899, 2000, False)
      if pair and not pair.retired:
        try:
          output = pair.run(meta, wide, buffers, {}, {}, False, veto=veto if case == 'brownout' and frame == fault else None)
        except (TimeoutError, ValueError) as exc:
          stopped = {'frame': frame, 'kind': type(exc).__name__, 'input_age_ms': round((ready-min(meta.timestamp_eof, wide.timestamp_eof))/1e6, 3),
                     'elapsed_ms': round((time.monotonic_ns()-ready)/1e6, 3), 'reason': str(exc)[:90]}
          break
        if pair.winner is lite and first_local is None:
          first_local = frame
        if pair.winner is lite and not pair.retired:
          if pair.pending is not None:
            pending_frames += 1
          else:
            reserve_frames += 1
        if pair.retired:
          retired_at, reason = frame, pair.fault
      else:
        lite.stage(buffers)
        token = (frame, meta.timestamp_eof, frame, wide.timestamp_eof)
        lite.connection.send(('paired', token, {}, {}))
        echoed, output = lite.receive(.15)
        if echoed != token:
          raise RuntimeError('mismatched local response')
      stamp = time.monotonic_ns()
      if (output['frame'], output['wide']) != (frame % 256, 255 - frame % 256):
        raise RuntimeError('camera memory changed in flight')
      sources.append('external_' + backend if pair and pair.winner is big else 'local_cpu')
      published.append(stamp)
      latency.append(stamp-ready)
      ages.append(stamp-min(meta.timestamp_eof, wide.timestamp_eof))
      compute.append(output['elapsed'])
    gaps = [b-a for a, b in zip(published, published[1:], strict=False)]
    injected = case not in ('local', 'paired')
    switch = fault if injected and len(sources) > fault and sources[fault] == 'local_cpu' and sources[fault-1] != 'local_cpu' else None
    expected_trigger = (switch == fault and retired_at in (fault, fault + 1)) if injected else retired_at is None
    return {'case': case, 'selected': dict(Counter(sources)), 'injection_frame': fault if injected else None,
            'requested_frames': frames, 'completed_frames': len(sources), 'stopped': stopped,
            'cuda_warmup_nodes': big.ready['cuda_warmup_nodes'] if big else 0,
            'older_eof_to_selection_ms': distribution(ages), 'ages_at_least_50_ms': sum(age >= PERIOD_NS for age in ages),
            'switch_eof_to_selection_ms': round(ages[switch]/1e6, 3) if switch is not None else None,
            'first_local': first_local, 'retired_at': retired_at, 'reason': reason,
            'local_after_timely_gpu': reserve_frames, 'local_while_pending': pending_frames,
            'unexpected_local_frames': sources[:fault if injected else frames].count('local_cpu') if big else 0,
            'trigger_observed': stopped is None and expected_trigger,
            'selected_worker_ms': distribution(compute), 'input_to_selection_ms': distribution(latency),
            'selection_gap_ms': distribution(gaps), 'gaps_over_50_ms': sum(g > PERIOD_NS for g in gaps),
            'switch_gap_ms': round(gaps[switch-1]/1e6, 3) if switch is not None else None}


def frame_budget_met(result):
  # Use integer counters from the raw nanosecond samples. A printed
  # 50.000 ms can still be late. This gate covers only the selection stage.
  return (result['trigger_observed'] is True and result['stopped'] is None
          and result['completed_frames'] == result['requested_frames']
          and result['unexpected_local_frames'] == 0
          and result['ages_at_least_50_ms'] == 0 and result['gaps_over_50_ms'] == 0)


def read_cadence(args):
  from .log_report import CameraTiming, events, summarize
  clock = CameraTiming()
  if args.timing_log:
    summarize(events(args.timing_log), cameras=clock)
  elif args.timing_device:
    import requests
    from .device_report import report
    with requests.Session() as client:
      client.trust_env = False
      report(client, args.timing_device, cameras=clock)
  else:
    return None
  return clock.cadence(args.frames)


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--frames', type=int, default=60)
  parser.add_argument('--case', choices=CASES)
  parser.add_argument('--external', choices=('cpu', 'cuda'), default='cpu')
  parser.add_argument('--require-frame-budget', action='store_true',
                      help='Exit 3 on selection timing violations or unexpected fallback after all scenarios ran.')
  source = parser.add_mutually_exclusive_group()
  source.add_argument('--timing-log', type=Path, help='Replay camera timing only, with synthetic images.')
  source.add_argument('--timing-device', help='Read one rlog from an authorized parked LAN device for timing only.')
  args = parser.parse_args()
  import onnxruntime
  try:
    cadence = read_cadence(args)
  except Exception as exc:
    parser.exit(1, f'Timing source unavailable ({type(exc).__name__}). Check recording, frame count and parked state.\n')
  results = [run(case, args.frames, args.external, cadence=cadence) for case in ([args.case] if args.case else CASES)]
  for result in results:
    result['frame_budget_met'] = frame_budget_met(result)
  print(json.dumps({'synthetic_inputs': True, 'both_workers_cpu': args.external == 'cpu' or args.case == 'local',
                    'model_sha256': DIGEST, 'onnxruntime': onnxruntime.__version__,
                    'recorded_camera_timing': cadence is not None, 'results': results}, indent=2))
  if any(not result['trigger_observed'] for result in results):
    raise SystemExit(2)
  if args.require_frame_budget and any(not result['frame_budget_met'] for result in results):
    raise SystemExit(3)
