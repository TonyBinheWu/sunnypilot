import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
from types import SimpleNamespace

import numpy as np
import pytest

from openpilot.selfdrive.alpamayo import carrot, install, qualify, runtime, selected


def test_published_graph_recipe_is_byte_identical():
  # The Asius gfx1200 release hashes these sources via graph_cache.configure.
  # Changes require a matching published archive; C4-specific checks belong in the adapter.
  digest = hashlib.sha256()
  sources = [*(install.HERE/'selected').rglob('*.py'), install.HERE/'model.py', install.HERE/'amd_attention.py']
  for path in sorted(sources):
    digest.update(path.relative_to(install.HERE).as_posix().encode())
    digest.update(path.read_bytes())
  assert digest.hexdigest() == '40178f3cb0bda500d23cf0d9d60b88504e946b0bc0245d60f8a5b9c69e6c679a'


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


@pytest.mark.parametrize('mib', [8176, 6144])
def test_selected_adapter_checks_board_before_allocating_weights(tmp_path, monkeypatch, mib):
  noise = tmp_path/'noise.npy'
  np.save(noise, np.zeros((1, 64, 2), dtype=np.float32))
  config = {'cache': str(tmp_path), 'inference': dict(checkpoint=tmp_path, fp8_cache=tmp_path, prefill_calibration=tmp_path,
                                                     initial_noise=noise, power_limit_w=100)}
  device = SimpleNamespace(arch='gfx1200', renderer=SimpleNamespace(target='USB+AMD:LLVM:gfx1200'),
                           iface=SimpleNamespace(dev_impl=SimpleNamespace(vram_size=mib << 20)))
  class Devices(dict):
    DEFAULT = 'USB+AMD'
  calls = []
  parallel = SimpleNamespace(value=6)
  monkeypatch.setitem(sys.modules, 'tinygrad.helpers', SimpleNamespace(PARALLEL=parallel))
  monkeypatch.setitem(sys.modules, 'tinygrad', SimpleNamespace(Device=Devices({'USB+AMD': device})))
  monkeypatch.setattr(selected.runtime, 'environment', lambda cache, watts: calls.append(('environment', watts)))
  monkeypatch.setattr(selected.runtime, 'require_firmware', lambda cache: calls.append(('firmware', cache)))
  marker = tmp_path/'gpu-startup.json'
  digest = 'd'*64
  def load(recipe):
    assert parallel.value == 0
    calls.append(('weights', recipe.power_limit_w))
    device_stage = json.loads(marker.read_bytes())
    assert device_stage['stage'] == 'device_verified' and device_stage['vram_bytes'] == mib << 20
    return SimpleNamespace(manifest={'fp8_weights_sha256': digest})
  monkeypatch.setattr(selected, 'ShadowAdapter', load)
  if mib == 6144:
    with pytest.raises(ValueError, match='supports 8 or 16'):
      runtime.load_adapter(config, startup_path=marker)
    assert json.loads(marker.read_bytes())['stage'] == 'opening_device'
    assert calls == [('environment', 100), ('firmware', tmp_path)]
  else:
    adapter = runtime.load_adapter(config, startup_path=marker)
    assert adapter.manifest == dict(arch='gfx1200', vram_bytes=mib << 20, nominal_vram_bytes=8 << 30, fp8_weights_sha256=digest)
    done = json.loads(marker.read_bytes())
    assert (done['stage'], done['weights_sha256']) == ('weights_verified', digest)
    assert calls == [('environment', 100), ('firmware', tmp_path), ('weights', 100)]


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


@pytest.mark.parametrize('outcome', ['pass', 'missing', 'incomplete', 'bad_trajectory', 'slow'])
def test_replay_uses_complete_pairs_and_rejects_real_model_failures(tmp_path, monkeypatch, outcome):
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
  def predict(adapter, arrays, meta, *, hash_inputs):
    events.append('predict')
    trajectory = ground.copy()
    if outcome == 'bad_trajectory':
      trajectory[-1, 1] = .51
    return {'inference_ms': 751 if outcome == 'slow' else 100, 'prediction': {'xyz': trajectory[None]}}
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
    with pytest.raises(ValueError, match='error limit|latency limit'):
      qualify.qualify(tmp_path)
    assert events == ['warmup', 'predict', 'closed'] and not report.exists()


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
