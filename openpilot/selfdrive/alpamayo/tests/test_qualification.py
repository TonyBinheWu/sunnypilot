import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
from types import SimpleNamespace

import numpy as np
import pytest

from openpilot.selfdrive.alpamayo import carrot, inference, install, qualify, runtime, selected


def test_published_graph_recipe_is_byte_identical():
  # The Asius gfx1200 release hashes these sources via graph_cache.configure.
  # Changes require a matching published archive; C4-specific checks belong in the adapter.
  digest = hashlib.sha256()
  sources = [*(install.HERE/'selected').rglob('*.py'), install.HERE/'model.py', install.HERE/'amd_attention.py']
  for path in sorted(sources):
    digest.update(path.relative_to(install.HERE).as_posix().encode())
    digest.update(path.read_bytes())
  assert digest.hexdigest() == '40178f3cb0bda500d23cf0d9d60b88504e946b0bc0245d60f8a5b9c69e6c679a'


@pytest.mark.parametrize('damage', [None, 'short', 'long', 'proof', 'tail'])
def test_weight_upload_reuses_one_host_buffer_and_preserves_gpu_verification(tmp_path, monkeypatch, damage):
  data = bytes(range(31))
  chunk, leaf_group = 7, 8
  monkeypatch.setattr(inference, 'WEIGHT_CHUNK_BYTES', chunk)
  uploaded = bytearray(len(data))
  staging = []
  pending = []
  copied_lengths = []
  checked = []
  class Buffer:
    def __init__(self, device, size, opaque=None):
      self.device, self.size, self.opaque = device, size, opaque
    def ensure_allocated(self):
      return self
    def view(self, size, offset):
      self.at = offset
      return self
    def copy_from(self, host):
      assert not pending and host.device == 'NPY'
      staging.append(id(host.opaque.obj))
      pending.append((self.at, host.opaque))
  def synchronize():
    offset, view = pending.pop()
    copied_lengths.append(len(view))
    uploaded[offset:offset+len(view)] = view
  class Device(dict):
    DEFAULT = 'AMD'
  devices = Device(AMD=SimpleNamespace(synchronize=synchronize))
  monkeypatch.setitem(sys.modules, 'tinygrad', SimpleNamespace(Device=devices))
  monkeypatch.setitem(sys.modules, 'tinygrad.device', SimpleNamespace(Buffer=Buffer))
  def verify(storage, size, proofs, tail):
    assert not pending and storage.device == 'AMD' and size == len(data)
    assert bytes(uploaded) == data and tail == data[-(len(data) % leaf_group):]
    checked.append(proofs)
    if damage in ('proof', 'tail'):
      raise ValueError('GPU verification failed')
  monkeypatch.setattr(selected, 'weights', SimpleNamespace(_LEAF=leaf_group, _LANES=1, _verify_storage=verify), raising=False)
  file = tmp_path/'weights.bin'
  file.write_bytes(data)
  with file.open('rb') as stream:
    if damage in ('long', 'short'):
      advertised = len(data) + (1 if damage == 'short' else -1)
      with pytest.raises(ValueError, match='size differs'):
        inference._upload_weights(stream, advertised, b'proofs')
      assert not staging and not checked
      return
    if damage:
      with pytest.raises(ValueError, match='GPU verification failed'):
        inference._upload_weights(stream, len(data), b'proofs')
    else:
      stages = []
      with inference.startup_progress(stages.append):
        assert inference._upload_weights(stream, len(data), b'proofs').device == 'AMD'
      assert stages == ['uploading_weights', 'verifying_weights', 'packing_weights']
      assert inference._startup_record.get() is None
  assert copied_lengths == [7, 7, 7, 7, 3] and len(set(staging)) == 1 and checked == [b'proofs']


@pytest.mark.parametrize('size', [33, 47, 48, 64, 79, 80, 91])
def test_weight_batches_verify_each_leaf_and_tail_without_gaps(monkeypatch, size):
  monkeypatch.setattr(inference, 'VERIFY_BATCH_BYTES', 35)
  original = bytes(range(size))
  storage = bytearray(original)
  class Storage:
    def view(self, count, offset):
      return SimpleNamespace(ensure_allocated=lambda: storage[offset:offset+count])
  def hashes(buf):
    return b''.join(hashlib.sha256(buf[i:i+4]+bytes(16)).digest() for i in range(0, len(buf)-len(buf)%4, 4))
  def verify(buf, count, proofs, tail):
    aligned = count-count%16
    assert count == len(buf) and 0 < aligned <= 32
    if hashes(buf[:aligned]) != proofs or buf[aligned:] != tail:
      raise ValueError('mismatch')
  weights = SimpleNamespace(_LEAF=4, _LANES=4, _verify_storage=verify)
  proofs = hashes(original)
  tail = original[size-size%16:]
  def check(expected):
    inference._verify_weight_batches(weights, Storage(), size, expected, tail)
  check(proofs)
  with pytest.raises(ValueError, match='incomplete'):
    check(proofs[:size//16*128-1])
  for index in range(size):
    storage[index] ^= 1
    with pytest.raises(ValueError, match='mismatch'):
      check(proofs)
    storage[index] ^= 1


@pytest.mark.parametrize('size', [0, 1, 2, 13, 14, 15, 16, 127])
def test_bf16_reference_checksum_matches_global_indices_and_zero_padded_tail(monkeypatch, size):
  rng = np.random.default_rng(51)
  halves = rng.integers(0, 65536, size=size, dtype=np.uint16)
  halves.flags.writeable = False
  monkeypatch.setattr(inference, 'HASH_BLOCK_WORDS', 7)
  multiplier = 2654435761
  words = [int(halves[i]) | ((int(halves[i+1]) if i+1 < size else 0) << 16) for i in range(0, size, 2)]
  expected = sum(word * (i*multiplier + 1) for i, word in enumerate(words)) & 0xffffffff
  assert inference._weight_word_hash(halves, multiplier) == expected


def test_graph_cache_repairs_legacy_marker_and_missing_files_offline(tmp_path, monkeypatch):
  monkeypatch.setattr(install, 'ROOT', tmp_path)
  monkeypatch.setattr(install, 'STATUS', tmp_path/'status.json')
  cache = tmp_path/'cache'
  cache.mkdir()
  archive = tmp_path/'downloads'/'test.tar.gz'
  archive.parent.mkdir()
  with tarfile.open(archive, 'w:gz') as tar:
    for name, data in [('tinygrad.db', b'compiler'), ('graphs/a.pkl', b'first'), ('graphs/b.pkl', b'second')]:
      member = tarfile.TarInfo(name)
      member.size = len(data)
      tar.addfile(member, io.BytesIO(data))
  pin = {'path': archive.name, 'bytes': archive.stat().st_size, 'sha256': install.file_sha256(archive)}
  release = {'graph_cache': {'gfx1200': pin}, 'repository': 'test', 'prefix': '', 'revision': 'test'}
  marker = cache/'graph-cache.installed'
  marker.write_text(pin['sha256'])
  monkeypatch.setattr(install.urllib.request, 'urlopen', lambda *a, **kw: pytest.fail('Using a verified offline archive'))
  install.install_graphs(release, cache)
  assert install.graph_cache_present(cache, pin)
  (cache/'graphs'/'a.pkl').unlink()
  assert not install.graph_cache_present(cache, pin)
  install.install_graphs(release, cache)
  assert (cache/'graphs'/'a.pkl').read_bytes() == b'first'
  assert archive.exists() and install.graph_cache_present(cache, pin)
  (cache/'tinygrad.db').write_bytes(b'updated compiler cache')
  install.install_graphs(release, cache)
  assert (cache/'tinygrad.db').read_bytes() == b'updated compiler cache'


@pytest.mark.parametrize('adapter_fails,has_vram', [(False, True), (False, False), (True, False)])
def test_pinned_adapter_owns_first_gpu_access(tmp_path, monkeypatch, adapter_fails, has_vram):
  from openpilot.selfdrive.modeld import compute_coordinator as coord
  monkeypatch.setattr(coord, 'owner', coord.GpuOwner())
  monkeypatch.setattr(coord, 'OWNER', tmp_path/'owner')
  monkeypatch.setattr(coord, 'POWER_TRIP', tmp_path/'trip')
  noise = tmp_path/'noise.npy'
  np.save(noise, np.zeros((1, 64, 2), dtype=np.float32))
  config = {'cache': str(tmp_path), 'inference': dict(checkpoint=tmp_path, fp8_cache=tmp_path, prefill_calibration=tmp_path,
                                                     initial_noise=noise, power_limit_w=100)}
  marker = tmp_path/'gpu-startup.json'
  device = SimpleNamespace(arch='gfx1200', renderer=SimpleNamespace(target='USB+AMD:LLVM:gfx1200'),
                           iface=SimpleNamespace(dev_impl=SimpleNamespace(vram_size=(8176 << 20) if has_vram else None)))
  # No wrapper may import tinygrad or initialize the backend before the author's constructor.
  monkeypatch.setitem(sys.modules, 'tinygrad', None)
  def load(settings):
    assert settings == {**config['inference'], 'cache_dir': str(tmp_path)}
    assert json.loads(marker.read_bytes())['stage'] == 'loading_adapter'
    if adapter_fails:
      raise RuntimeError('upload failed')
    return SimpleNamespace(manifest={'arch': 'gfx1200', 'fp8_weights_sha256': 'd'*64},
                           runtime=SimpleNamespace(backend=SimpleNamespace(device=device)))
  monkeypatch.setattr(selected, 'ShadowAdapter', load)
  if adapter_fails:
    with pytest.raises(RuntimeError, match='upload failed'):
      runtime.load_adapter(config, startup_path=marker)
    assert json.loads(marker.read_bytes())['stage'] == 'loading_adapter'
  else:
    adapter = runtime.load_adapter(config, startup_path=marker)
    done = json.loads(marker.read_bytes())
    assert (done['stage'], done['weights_sha256']) == ('weights_verified', 'd'*64)
    assert adapter.manifest.get('vram_bytes') == ((8176 << 20) if has_vram else None)


@pytest.mark.parametrize('ram_delta,disk_delta,reason', [(-1, 0, 'system_ram'), (0, -1, 'recording_disk'), (0, 0, None)])
def test_resource_reserves_report_exact_boundary(tmp_path, monkeypatch, ram_delta, disk_delta, reason):
  ram_min = runtime.MEMORY_RESERVE + runtime.INPUT_LIMIT
  total = 60*1024**3 + 1
  disk_min = (total + 9)//10 + runtime.OUTPUT_HEADROOM
  monkeypatch.setattr(runtime, 'available_memory', lambda: ram_min + ram_delta)
  monkeypatch.setattr(runtime.shutil, 'disk_usage', lambda _: SimpleNamespace(total=total, free=disk_min + disk_delta))
  shortage = runtime.resource_shortage(tmp_path, runtime.INPUT_LIMIT)
  assert runtime.memory_ok(runtime.INPUT_LIMIT) == (ram_delta >= 0)
  assert runtime.storage_ok(tmp_path, runtime.OUTPUT_HEADROOM) == (disk_delta >= 0)
  if reason:
    required = ram_min if reason == 'system_ram' else disk_min
    assert shortage.snapshot == dict(resource=reason, required_bytes=required, available_bytes=required-1)
  else:
    assert shortage is None
  assert runtime.disk_reserve(10*1024**3) == 5*1024**3


def test_supervisor_waits_for_reserves_before_retrying(tmp_path, monkeypatch):
  from contextlib import nullcontext
  from openpilot.selfdrive.alpamayo import shadowd
  cfg, out = tmp_path/'config.json', tmp_path/'logs'
  out.mkdir()
  cfg.write_text(json.dumps(dict(output=str(out), python=str(cfg), inference={})))
  monkeypatch.setattr(install, 'config_path', lambda: cfg)
  monkeypatch.setattr(shadowd.os, 'sched_setaffinity', lambda *_: None)
  monkeypatch.setattr(shadowd.os, 'umask', lambda *_: None)
  monkeypatch.setattr(shadowd.signal, 'signal', lambda *_: None)
  monkeypatch.setattr(shadowd, 'planner_mode', lambda: True)
  monkeypatch.setattr(shadowd, 'cache_directory', lambda *_: tmp_path)
  monkeypatch.setattr(runtime, 'private_output', lambda p: p)
  monkeypatch.setattr(runtime, 'ram_handoff', lambda: nullcontext(tmp_path))
  waits, sessions = [], []
  paused = runtime.ResourceShortage('recording_disk', 12, 34)
  probes = iter([None, paused, paused, None, None])
  monkeypatch.setattr(runtime, 'resource_shortage', lambda *_: next(probes))
  monkeypatch.setattr(shadowd.time, 'sleep', waits.append)
  def supervise(config, config_path, python, root, handoff, cache, boot):
    sessions.append(root)
    if len(sessions) == 1:
      raise runtime.ResourceShortage('system_ram', 11, 33)
  monkeypatch.setattr(shadowd, 'supervise', supervise)
  shadowd.main()
  assert len(sessions) == len(list(out.iterdir())) == 2
  assert waits == [15, 5, 5]
  assert not (sessions[1]/'supervisor-error.json').exists()
  recorded = json.loads((sessions[0]/'supervisor-error.json').read_bytes())
  assert (recorded['resource'], recorded['available_bytes'], recorded['required_bytes']) == ('system_ram', 11, 33)


def test_unreadable_camera_video_is_recoverable(tmp_path):
  config = install.configuration(json.loads(install.RELEASE.read_bytes()))
  config['cache'] = str(tmp_path)
  (tmp_path/'ecamera.hevc').write_bytes(b'incomplete video')
  frames = [(SimpleNamespace(camera=camera), 999) for camera in qualify.VIDEO]
  with pytest.raises(qualify.RecordingUnavailable):
    qualify.decode_windows(tmp_path, config, [(None, frames, None, 'left')])


@pytest.mark.parametrize('stop', [False, True])
def test_serial_warmup_chains_real_outputs_only_within_synthetic_run(stop):
  prefill, cos, sin = object(), object(), object()
  trace, fences = [], []
  class Decoder:
    def decode(self, logits, c, s, position, step, count):
      assert c is cos and s is sin and count == 6
      output = object()
      trace.append((logits, output, position, step))
      if stop:
        raise RuntimeError('device stopped')
      return output, [step]
  decoder = Decoder()
  def synthetic_run():
    _, tokens = decoder.decode(prefill, cos, sin, 1999, 0, 6)
    assert tokens == [0]
  adapter = SimpleNamespace(runtime=SimpleNamespace(decoder=decoder), warmup=synthetic_run, synchronize=lambda: fences.append(True))
  if stop:
    with pytest.raises(RuntimeError, match='device stopped'):
      runtime.warmup_serial_chain(adapter)
  else:
    runtime.warmup_serial_chain(adapter)
    assert [row[0] for row in trace] == [prefill, trace[0][1], trace[1][1], trace[2][1], prefill]
    assert [(row[2], row[3]) for row in trace] == [(1999, 0), (2005, 6), (2011, 12), (2017, 18), (1999, 0)]
    assert len(fences) == 4
  assert 'decode' not in vars(decoder)


def test_all_fresh_image_counts_and_upload_paths_are_captured_before_first_real_input(monkeypatch):
  synthetic_noise = object()
  calls = []
  batches = [(i * 720, (i + 1) * 720, 1) for i in range(10)]
  # One shape already has both captures; it must not allocate a second pair or dispatch redundant uploads.
  inputs = SimpleNamespace(batches=batches, uploads={4*720: (None, None, SimpleNamespace(cnt=4), SimpleNamespace(cnt=3))},
                           static_dirty=False, rotary_dirty=False, rotary_transfer=SimpleNamespace(cnt=1))
  def upload(noise, missing):
    assert noise is synthetic_noise and list(missing) == list(range(len(missing)))
    if inputs.rotary_dirty:
      inputs.rotary_transfer.cnt += 1
      inputs.rotary_dirty = False
    path = 2 if inputs.static_dirty else 3
    pair = inputs.uploads.setdefault(len(missing)*720, (None, None, SimpleNamespace(cnt=0), SimpleNamespace(cnt=0)))
    pair[path].cnt += 1
    calls.append((len(missing), path))
    inputs.static_dirty = False
  inputs.upload = upload
  selected = SimpleNamespace(inputs=inputs, noise=synthetic_noise)
  adapter = SimpleNamespace(runtime=selected, warmup=lambda: calls.append('upstream'), synchronize=lambda: calls.append('fence'))
  monkeypatch.setattr(runtime, 'warmup_serial_chain', lambda adapter: adapter.warmup())
  runtime.warmup_adapter(adapter)
  assert calls[0] == 'upstream' and calls[2::2] == ['fence'] * 60
  assert set(calls[1::2]) == {(n, path) for n in range(11) if n != 4 for path in (2, 3)}
  assert all(min(full.cnt, ids.cnt) >= 3 for _, _, full, ids in inputs.uploads.values())
  assert inputs.static_dirty and inputs.rotary_dirty and inputs.rotary_transfer.cnt == 3


@pytest.mark.parametrize('outcome', ['pass', 'missing', 'incomplete', 'bad_trajectory', 'slow_first', 'bad_speed'])
def test_replay_uses_complete_pairs_and_rejects_real_model_failures(tmp_path, monkeypatch, capsys, outcome):
  monkeypatch.setattr(install, 'ROOT', tmp_path)
  monkeypatch.setattr(install, 'CONFIG', tmp_path/'config.json')
  install.CONFIG.write_text('{}')
  states = []
  monkeypatch.setattr(install, 'status', lambda step, text, **info: states.append((step, info)))
  candidates = [Path('broken'), Path('straight'), Path('right')]
  if outcome != 'missing':
    candidates.append(Path('left'))
  monkeypatch.setattr(qualify, 'replay_recordings', lambda root: (candidates, 'inventory'))
  def windows(directory, config, needed):
    scenario = 'left' if directory.name == 'broken' else directory.name
    if scenario in needed:
      yield [(None, None, None, scenario) for _ in range(3)]
  monkeypatch.setattr(qualify, 'recorded_windows', windows)
  ground = np.zeros((15, 2))
  ground[:, 0] = np.arange(1, 16)
  def decode(directory, config, selections):
    if directory.name == 'broken':
      raise qualify.RecordingUnavailable('truncated video')
    if outcome == 'incomplete' and directory.name == 'left':
      selections = selections[:2]
    return [({}, {'vehicle_history': {'speed_m_s': 10.}}, ground, row[3]) for row in selections]
  monkeypatch.setattr(qualify, 'decode_windows', decode)
  events = []
  adapter = SimpleNamespace(manifest={'arch': 'gfx1200', 'vram_bytes': 8176 << 20, 'nominal_vram_bytes': 8 << 30,
                                      'fp8_weights_sha256': 'digest'}, warmup=lambda: events.append('warmup'),
                            close=lambda: events.append('closed'))
  monkeypatch.setattr(runtime, 'load_adapter', lambda config: adapter)
  monkeypatch.setattr(runtime, 'warmup_adapter', lambda adapter: adapter.warmup())
  def predict(adapter, arrays, meta, *, hash_inputs):
    events.append('predict')
    trajectory = ground.copy()
    if outcome == 'bad_trajectory':
      trajectory[-1, 1] = .51
    if outcome == 'bad_speed':
      trajectory[0, 0] += .21
    latency = 751 if outcome == 'slow_first' and events.count('predict') == 1 else 100
    return {'inference_ms': latency, 'prediction': {'xyz': trajectory[None], 'timings_ms': {'vision': 36.51},
            'generated_tokens': 17, 'selected_metrics': {'vision_misses': 10}, 'reasoning': 'private sample text'}}
  monkeypatch.setattr(runtime, 'run_prediction', predict)
  report = tmp_path/'replay-result.json'
  if outcome == 'missing':
    assert not qualify.qualify(tmp_path)
    assert states[-1] == ('waiting_recordings', {'inventory': 'inventory'})
    assert not events and not report.exists()
  elif outcome == 'incomplete':
    with pytest.raises(ValueError, match='three recorded samples'):
      qualify.qualify(tmp_path)
    assert not events and not report.exists()
  elif outcome == 'pass':
    assert qualify.qualify(tmp_path)
    samples = json.loads(report.read_bytes())['samples']
    assert [s['scenario'] for s in samples] == ['straight'] * 3 + ['right'] * 3 + ['left'] * 3
    assert [s['completed'] for _, s in states if s.get('stage') == 'predict'] == list(range(1, 10))
    assert events == ['warmup'] + ['predict'] * 9 + ['closed']
  else:
    failure_count = 1 if outcome == 'slow_first' else 9
    with pytest.raises(ValueError, match=rf'{failure_count}/9 samples failed.*(error limit|latency limit|speed error)'):
      qualify.qualify(tmp_path)
    assert events == ['warmup'] + ['predict'] * 9 + ['closed'] and not report.exists()
  if outcome not in ('incomplete', 'missing'):
    output = capsys.readouterr().out
    rows = [json.loads(row.removeprefix('Alpamayo replay sample ')) for row in output.splitlines() if row.startswith('Alpamayo replay sample ')]
    assert [row['sample'] for row in rows] == list(range(1, 10))
    assert all((row['stage_wall_ms'], row['vision_misses'], row['generated_tokens']) == ({'vision': 36.5}, 10, 17) for row in rows)
    assert 'private sample text' not in output
    if outcome == 'slow_first':
      assert rows[0]['errors'] and all(not row['errors'] for row in rows[1:])


@pytest.mark.parametrize('advance', [False, True])
def test_parked_watchdog_uses_real_progress(tmp_path, monkeypatch, advance):
  monkeypatch.setattr(install, 'ROOT', tmp_path)
  monkeypatch.setattr(install, 'STATUS', tmp_path/'status.json')
  clock = [0.]
  child = SimpleNamespace(pid=1234, returncode=None)
  def poll():
    if advance and clock[0] >= 3:
      child.returncode = 0
    return child.returncode
  def sleep(step):
    clock[0] += step
    install.status('verify', 'Checking recorded trajectories', stage='predict', completed=int(clock[0] * 2) if advance else 1)
  child.poll = poll
  child.wait = lambda **kw: child.returncode
  monkeypatch.setattr(carrot.time, 'sleep', sleep)
  monkeypatch.setattr(carrot.time, 'monotonic', lambda: clock[0])
  monkeypatch.setattr(carrot.subprocess, 'Popen', lambda *a, **kw: child)
  monkeypatch.setattr(carrot.os, 'killpg', lambda pid, sig: setattr(child, 'returncode', -sig))
  if advance:
    carrot.guarded(['verify'], lambda: True, None, mode='offroad', idle_timeout=1)
    assert child.returncode == 0
  else:
    with pytest.raises(ValueError, match='No verification progress.*Checking recorded trajectories'):
      carrot.guarded(['verify'], lambda: True, None, mode='offroad', idle_timeout=1)
    assert child.returncode < 0
