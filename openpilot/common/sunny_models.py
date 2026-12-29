"""Immutable sunnypilot selector snapshot and offroad installation for both accelerators."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import urllib.request
import uuid
import zipfile
from functools import lru_cache

from openpilot.common import big_model_catalog as library, openpilot10_models as op10
from openpilot.common.egpu_diagnostics import WATCHDOG_REASONS
from openpilot.common.model_download import copy_download, notify

# Plain kernels retain their build metadata. The loader uses the tinygrad submodule
# paired with sunnypilot modeld_v2 at abada631, which reads both catalog generations.
LAT2V = 'lat2v'
EDGE_C4 = 'alpamayo-2-edge-c4'
EDGE_C4_NAME = 'Alpamayo 2 Edge C4 (Dual, Experimental)'
EDGE_R2 = 'alpamayo-2-edge-c4-r2'
EDGE_NAMES = {EDGE_C4: EDGE_C4_NAME, EDGE_R2: 'Alpamayo 2 Edge C4 r2 (Dual, Experimental)'}
EDGE_MODELS = tuple(EDGE_NAMES)
ALPAMAYO_MODELS = (LAT2V, *EDGE_MODELS)
ETCW = 'sunny-28-24-b42fec8f40'
ETCW_TW = f'{ETCW}-tw-sides-v1'
ETCW_DUAL = f'{ETCW}-tw-dual-v2'
ETCW_FOVEATED = f'{ETCW}-pr2144-tw-v1'
ETCW_COMPACT = f'{ETCW}-compact-v1'
ETCW_REVISION = 2
ETCW_CHOICE = f'{ETCW}-r{ETCW_REVISION}'
LAT2V_3 = 'lat2v-3'
LAT2V_NAME = 'lat2v (Nvidia)'
LAT2V_PARK_MESSAGES = {
  'forced_offroad': 'Waiting for confirmed Park, standstill and inactive controls.',
  'engaged': 'Disengage assistance and park the vehicle.',
  'offroad': 'Turn the ignition off or enable forced offroad in Park.',
}

RUNTIME_REF = '92b742f711c7d216fd3ed7a46a30a959e3c43bd4'
RUNTIME_SHA = 'b51c8befd2a9ee06e9e500531ef99da379c7f4b368f406d7d44e2e05e6efd7e6'
WARPS = {
  'driving_warp_1344x760_tinygrad.pkl': ('d776c72125156b5dd3eb59768409401e28c8a52a3a619cd3b9f02c10a156fda6', 3699072),
  'driving_warp_1928x1208_tinygrad.pkl': ('a3f13ed12e087817a86afd48b2496c66c4f61a1925065b676b2945e81fabaacd', 7924864),
  'big_driving_warp_1344x760_tinygrad.pkl': ('f1689356ff8e516f87e3d75f6b53e66953a11ee5a97e859b4808c9a16bfe671b', 3677806),
  'big_driving_warp_1928x1208_tinygrad.pkl': ('56cc9690e0e9fb719323d2c6646c1305e8bc6bbdfdc807724a605a0d0a37554b', 7904366),
}


def model_fidx(params):
  value = params.get("ModelFidx", return_default=True)
  return value if type(value) is int and 1 <= value <= 6 else 3


def versioned_label(label, revision):
  family, separator, attribution = label.partition('(')
  return f'{family.rstrip()}-{revision}{separator}{attribution}'


@lru_cache(maxsize=1)
def catalog():
  entries = json.loads((library.DIRECTORY / 'sunnypilot.json').read_bytes())
  entries[ETCW_CHOICE] = {**entries[ETCW], 'name': versioned_label(LAT2V_NAME, ETCW_REVISION), 'source_key': ETCW}
  # A distinct, opt-in gfx1200 bundle. Keep the old alias, download and boot ID intact.
  entries[LAT2V_3] = {
    **entries[ETCW], 'name': 'lat2v-3 (gfx1200, Experimental)',
    'sha256': '2336818213d513204a8f3389b6fa7f405fc2f8fca97835f73529bf95c881af0e',
    'url': 'https://github.com/TonyBinheWu/sunnypilot/releases/download/lat2v-3-gfx1200-r1/lat2v-3-gfx1200.pkl',
    'size': 798321283,
  }
  # Same immutable file, different camera pipeline. Never collapse this ID to the stock worker.
  entries[ETCW_TW] = {**entries[ETCW], 'name': 'ETCW Driving Full View TW (Experimental)', 'weight_key': ETCW, 'camera_view': 'sides'}
  entries[ETCW_DUAL] = {**entries[ETCW], 'name': 'ETCW Driving Full View TW Dual (Experimental)',
                        'weight_key': ETCW, 'camera_view': 'dual'}
  entries[ETCW_FOVEATED] = {**entries[ETCW], 'name': 'ETCW Driving Foveated TW 2144 (Experimental)',
                            'weight_key': ETCW, 'camera_view': 'etcw2144'}
  # The stock pixels of both cameras, picked on the device: 0.4 instead of 3.2 MB per frame over USB on a C4.
  entries[ETCW_COMPACT] = {**entries[ETCW], 'name': 'ETCW Driving Fast (Experimental)', 'weight_key': ETCW, 'camera_view': 'stock'}
  entries.update(op10.MODELS)
  return entries


def is_etcw(key):
  return key in (ETCW, ETCW_CHOICE, LAT2V_3, ETCW_TW, ETCW_DUAL, ETCW_FOVEATED, ETCW_COMPACT)


def requires_camera_pair(key):
  return key in ALPAMAYO_MODELS or key in op10.MODELS or 'camera_view' in catalog()[key]


def directory():
  return library.storage() / 'sunnypilot'


def warp_directory():
  return directory() / 'warps'


def model_file(key):
  return directory() / (catalog()[key]['sha256'] + '.pkl')


def runtime():
  return directory() / RUNTIME_REF


def digest(path):
  with path.open('rb') as f:
    return hashlib.file_digest(f, 'sha256').hexdigest()


def download(url, sha, path, offroad, limit, progress=None, name=None, size=None):
  name = name or path.name
  if path.is_file():
    notify(progress, 'verifying', name)
    if digest(path) == sha:
      return
  path.parent.mkdir(parents=True, exist_ok=True)
  with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
    temp = Path(f.name)
  try:
    notify(progress, 'connecting', name)
    with urllib.request.urlopen(url, timeout=45) as src, temp.open('wb') as dst:
      actual = copy_download(src, dst, offroad, limit, name, progress, size)
    if actual != sha or not offroad():
      raise ValueError('Model verification failed')
    temp.replace(path)
  finally:
    temp.unlink(missing_ok=True)


def install_runtime(offroad, progress=None, *, official=False):
  target = directory() / op10.RUNTIME if official else runtime()

  def ready(path):
    return (path / 'tinygrad/__init__.py').is_file() and (not official or (path / 'examples/openpilot/helpers.py').is_file())

  if ready(target):
    return
  if official and target.exists():
    raise ValueError('Incomplete openpilot 1.0 runtime')
  ref, sha = (op10.RUNTIME, op10.RUNTIME_SHA) if official else (RUNTIME_REF, RUNTIME_SHA)
  owner = 'tinygrad' if official else 'sunnypilot'
  archive = directory() / (ref + '.zip')
  download(f'https://codeload.github.com/{owner}/tinygrad/zip/' + ref, sha, archive, offroad, 25 << 20, progress, 'tinygrad.zip')
  notify(progress, 'installing', 'tinygrad')
  prefix = f'tinygrad-{ref}/'
  with tempfile.TemporaryDirectory(dir=directory()) as tmp:
    dest = Path(tmp) / 'runtime'
    with zipfile.ZipFile(archive) as z:
      for info in z.infolist():
        if info.is_dir() or not (info.filename.startswith(prefix + 'tinygrad/') or
                                 (official and info.filename == prefix + 'examples/openpilot/helpers.py')):
          continue
        if not offroad():
          raise ValueError('Installation interrupted')
        out = dest / info.filename.removeprefix(prefix)
        if not out.resolve().is_relative_to(dest.resolve()):
          raise ValueError('Invalid runtime path')
        out.parent.mkdir(exist_ok=True, parents=True)
        with z.open(info) as src, out.open('wb') as dst:
          shutil.copyfileobj(src, dst)
    if not ready(dest):
      raise ValueError('Missing tinygrad runtime')
    try:
      dest.rename(target)
    except OSError:
      if not ready(target):
        raise


def prefs(boot=False):
  value = library.read_json(directory() / ('boot.json' if boot else 'selection.json'))
  if boot and value.get('boot') != library.boot_id():
    return {}
  return value


def key_for(big, boot=False):
  selection = prefs(boot)
  if big and not boot and (request := lat2v_request(selection)):
    return request.get('model', LAT2V)
  key = selection.get('drive_big', selection.get('big')) if big and boot else selection.get('big' if big else 'small')
  if big and key in ALPAMAYO_MODELS:
    return key
  return key if isinstance(key, str) and catalog().get(key, {}).get('big') is big else None


def save(field, value):
  with library.library_lock():
    selection = prefs()
    if field == 'big':
      selection.pop('lat2v_install', None)
    library.atomic_json(directory() / 'selection.json', {**selection, field: value})


def lat2v_supported():
  try:
    from openpilot.system.hardware import HARDWARE
    return HARDWARE.get_device_type() == 'mici'
  except (ImportError, OSError):
    return False


def lat2v_request(selection=None):
  request = (prefs() if selection is None else selection).get('lat2v_install')
  if (isinstance(request, dict) and isinstance(request.get('id'), str) and request.get('model', LAT2V) in ALPAMAYO_MODELS
      and request.get('state') in ('queued', 'preparing', 'waiting_egpu', 'waiting_recordings', 'retry_download', 'failed')):
    return request
  return {}


def lat2v_install_status(park_block):
  request = lat2v_request()
  if not request:
    return {}
  state = request['state']
  result = {k: request[k] for k in ('state', 'detail', 'model') if k in request}
  if park_block and state in ('queued', 'preparing', 'retry_download'):
    result['state'] = 'waiting_offroad'
    if state != 'queued':
      result['previous_state'] = state
  if state != 'preparing':
    return result
  from openpilot.selfdrive.alpamayo.install import STATUS
  progress = library.read_json(STATUS)
  if not progress or progress.get('time', 0) < request.get('since', 0):
    return result
  if progress.get('step') == 'verify':
    result['previous_state' if park_block else 'state'] = 'verifying_gpu'
  result['progress'] = {'phase': progress.get('phase', 'installing'), 'file': progress.get('text', ''),
                        'received': progress.get('received', 0), 'total': progress.get('total')}
  if progress.get('step') == 'verify' and progress.get('stage'):
    result['progress'].update({k: progress[k] for k in ('stage', 'completed', 'count') if k in progress})
  return result


def lat2v_ready(key):
  from openpilot.selfdrive.alpamayo.install import ready
  if key in EDGE_MODELS:
    from openpilot.selfdrive.alpamayo import edge_c4
    return ready() and edge_c4.ready(key)
  return key == LAT2V and ready()


def edge_shadow_only(key):
  """Allow the experiment to run while keeping unverified plans out of driving decisions."""
  if key not in EDGE_MODELS:
    return False
  from openpilot.selfdrive.alpamayo import install
  return key_for(True, boot=True) != key or not lat2v_ready(key) or not install.replay_passed()


def _request(key, request_id, state):
  if key not in ALPAMAYO_MODELS:
    raise ValueError('Invalid Alpamayo model')
  request = {'id': request_id, 'state': state}
  if key != LAT2V:
    request['model'] = key
  return request


def queue_lat2v(key=LAT2V):
  with library.library_lock():
    selection = prefs()
    # An explicit choice of lat2v requests its eGPU planner. Apply the role
    # together with the selection; later manual role changes still take precedence.
    prefer_external = selection.get('primary') != 'auto'
    if lat2v_ready(key):
      if prefer_external or 'lat2v_install' in selection or selection.get('big') != key:
        selection.pop('lat2v_install', None)
        library.atomic_json(directory() / 'selection.json', {**selection, 'big': key, 'primary': 'auto'})
      return {}
    request = lat2v_request(selection)
    if not request or request['state'] == 'failed' or request.get('model', LAT2V) != key:
      request = _request(key, uuid.uuid4().hex, 'queued')
    if prefer_external or selection.get('lat2v_install') != request:
      library.atomic_json(directory() / 'selection.json', {**selection, 'lat2v_install': request, 'primary': 'auto'})
    return request


def cancel_lat2v_request():
  with library.library_lock():
    selection = prefs()
    if selection.pop('lat2v_install', None) is not None:
      library.atomic_json(directory() / 'selection.json', selection)


def update_lat2v_request(request_id, state, detail='', *, verified=None, inventory=None):
  """Publish progress or commit the installed next-boot model only for the current choice."""
  with library.library_lock():
    selection = prefs()
    current = lat2v_request(selection)
    if not current or current['id'] != request_id:
      return False
    if state == 'saved':
      if verified is None or not verified():
        return False
      selection.pop('lat2v_install')
      selection['big'] = current.get('model', LAT2V)
    else:
      request = _request(current.get('model', LAT2V), request_id, state)
      if detail:
        request['detail'] = detail
      if inventory is not None:
        request['inventory'] = inventory
      if state == 'preparing':
        request['since'] = time.time()
      elif request == current:
        return True
      selection['lat2v_install'] = request
    library.atomic_json(directory() / 'selection.json', selection)
    return True


def warp_url(sha, size):
  body = json.dumps({'operation': 'download', 'transfers': ['basic'], 'objects': [{'oid': sha, 'size': size}]}).encode()
  request = urllib.request.Request('https://huggingface.co/sunnypilot/sunnypilot-lfs.git/info/lfs/objects/batch', data=body,
                                   headers={'Content-Type': 'application/vnd.git-lfs+json', 'Accept': 'application/vnd.git-lfs+json'})
  with urllib.request.urlopen(request, timeout=30) as resp:
    obj, = json.loads(resp.read(65536))['objects']
  href = obj['actions']['download']['href']
  if obj['oid'] != sha or obj['size'] != size or not href.startswith('https://'):
    raise ValueError('Unexpected camera warp manifest')
  return href


def select(big, key, offroad, progress=None):
  prepare_catalog_model(big, key, offroad, progress)
  save('big' if big else 'small', key)


def prepare_catalog_model(big, key, offroad, progress=None):
  entry = catalog()[key]
  if entry['big'] != big or not offroad():
    raise ValueError('Park before selecting a model')
  if key in op10.MODELS:
    return op10.install(key, offroad, progress)
  install_runtime(offroad, progress)
  for name, (sha, size) in WARPS.items():
    if 'camera_view' not in entry and name.startswith('big_') == big:
      path = warp_directory() / name
      notify(progress, 'verifying', name)
      if not path.is_file() or digest(path) != sha:
        notify(progress, 'connecting', name)
        download(warp_url(sha, size), sha, path, offroad, size, progress, name, size)
  download(entry['url'], entry['sha256'], model_file(key), offroad, entry.get('size', 3 << 30), progress, entry['name'], entry.get('size'))
  if not offroad():
    raise ValueError('Park before selecting a model')


_choice_lock = threading.Lock()
_installer_lock = threading.Lock()


@contextmanager
def _model_lock(lock, filename, blocking):
  if not lock.acquire(blocking=blocking):
    raise BlockingIOError('Another model selection is in progress')
  try:
    path = directory() / filename
    try:
      safe = path.resolve() == library.storage().resolve() / 'sunnypilot' / filename
    except (OSError, RuntimeError):
      safe = False
    if not safe:
      raise ValueError('Invalid model lock path')
    directory().mkdir(parents=True, exist_ok=True)
    with path.open('a') as handle:
      if os.name == 'posix':
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
      yield
  finally:
    lock.release()


def choice_lock():
  """Admit one model change across native UI and web without queuing a stale choice."""
  return _model_lock(_choice_lock, '.choice.lock', False)


def installer_lock(*, blocking):
  # A selection may cancel the asynchronous worker before its last file write.
  return _model_lock(_installer_lock, '.installer.lock', blocking)


def model_items():
  from openpilot.common import internal_models as internal
  return ([(False, key, model[0]) for key, model in internal.MODELS.items()]
          + [(True, key, model['name']) for key, model in library.available().items()]
          + [(True, LAT2V, LAT2V_NAME), *[(True, key, name) for key, name in EDGE_NAMES.items()]]
          + [(row['big'], key, row['name']) for key, row in reversed(catalog().items())])


class Lat2vParkedError(ValueError):
  def __init__(self, reason):
    self.reason = reason
    super().__init__(LAT2V_PARK_MESSAGES[reason])


def lat2v_park_block(params):
  from openpilot.selfdrive.alpamayo.carrot import strictly_parked
  try:
    if params is not None:
      if strictly_parked(params):
        return None
      if params.get_bool('ForceOffroad') or params.get_bool('ForceOffroadActive'):
        return 'forced_offroad'
      if params.get_bool('IsEngaged'):
        return 'engaged'
  except OSError:
    pass
  return 'offroad'


def lat2v_install_requested(started, params, _CP):
  if started:
    return False
  request = lat2v_request()
  return bool((request or etcw_prepare_needed()) and lat2v_supported() and lat2v_park_block(params) is None)


def etcw_cached():
  cache = library.read_json(directory() / 'etcw-ready.json')
  try:
    return (cache.get('sha256') == catalog()[ETCW]['sha256'] and
            cache.get('mtime_ns') == model_file(ETCW).stat().st_mtime_ns and
            (runtime() / 'tinygrad/__init__.py').is_file() and
            all((warp_directory() / name).is_file() for name in WARPS if name.startswith('big_')))
  except OSError:
    return False


def etcw_prepare_needed():
  return key_for(True) in ALPAMAYO_MODELS and not internal_primary() and not etcw_cached()


def choose_drive_fallback():
  """Choose once before drive processes start; never swap GPU workers mid-drive."""
  if prefs(True).get('big') not in ALPAMAYO_MODELS:
    return
  with library.library_lock():
    boot = prefs(True)
    if boot.get('big') not in ALPAMAYO_MODELS or internal_primary(True):
      return
    failure = library.read_json(directory() / 'load-status.json')
    token = failure.get('lat2v_failure_ns') if failure.get('True') == boot['big'] else None
    if token and token != failure.get('consumed_failure') and etcw_cached():
      boot['drive_big'] = ETCW
      library.atomic_json(directory() / 'load-status.json', {**failure, 'consumed_failure': token})
    elif not boot.pop('drive_big', None):
      return
    library.atomic_json(directory() / 'boot.json', boot)
  _lat2v_session_ready.cache_clear()


@lru_cache(maxsize=1)
def _lat2v_session_ready():
  key = key_for(True, boot=True)
  return key in ALPAMAYO_MODELS and not internal_primary(boot=True) and lat2v_supported() and lat2v_ready(key)


def lat2v_enabled(started, _params, CP):
  if not started:
    # A parked install can complete between drives on the same boot.
    _lat2v_session_ready.cache_clear()
    return False
  if CP.notCar or not _lat2v_session_ready():
    return False
  from openpilot.system.hardware.usbgpu import get_usbgpu_device
  bridge = get_usbgpu_device()
  return bridge is not None and bridge.speed_mbps >= 5000


def choose_model(big, key, offroad, progress=None, *, params=None):
  from openpilot.common import internal_models as internal
  with choice_lock():
    if key in ALPAMAYO_MODELS:
      if not big:
        raise ValueError('lat2v requires the external GPU')
      if not lat2v_supported():
        raise ValueError('lat2v requires a comma four')
      if params is None:
        from openpilot.common.params import Params
        params = Params()
      if not offroad() or not params.get_bool('IsOffroad') or params.get_bool('IsOnroad') or params.get_bool('IsEngaged'):
        raise Lat2vParkedError(lat2v_park_block(params) or 'offroad')
      return queue_lat2v(key)
    if not offroad():
      raise ValueError('Park before selecting a model')
    if key in catalog():
      select(big, key, offroad, progress)
    else:
      if big:
        library.select(key)
      else:
        internal.select(key, offroad, progress)
      save('big' if big else 'small', None)


def set_primary(role, offroad):
  with choice_lock():
    if role not in ('auto', 'internal') or not offroad():
      raise ValueError('Invalid primary model selection')
    save('primary', role)


def freeze_boot():
  with library.library_lock():
    if prefs(True).get('boot') != library.boot_id():
      selection = prefs()
      pending = lat2v_request(selection)
      if pending or selection.get('big') in ALPAMAYO_MODELS:
        key = pending.get('model', LAT2V) if pending else selection['big']
        supported = lat2v_supported()
        installed = supported and lat2v_ready(key)
        if pending and installed:
          selection.pop('lat2v_install')
          selection['big'] = key
          library.atomic_json(directory() / 'selection.json', selection)
        elif supported and pending.get('state') in ('failed', 'waiting_recordings', 'waiting_egpu'):
          # Older releases waited for a GPU replay. Resume the original selection as a package install.
          selection['lat2v_install'] = _request(key, pending['id'], 'queued')
          library.atomic_json(directory() / 'selection.json', selection)
        elif supported and not pending and not installed:
          selection['lat2v_install'] = _request(key, uuid.uuid4().hex, 'queued')
          library.atomic_json(directory() / 'selection.json', selection)
        # Freeze the requested model, not the state of the parked installer. A missing
        # big key selects the independent legacy eGPU catalog (often N16).
        if supported:
          selection['big'] = key
        elif selection.get('big') in ALPAMAYO_MODELS:
          selection.pop('big')
      selection.pop('lat2v_install', None)
      library.atomic_json(directory() / 'boot.json', {**selection, 'boot': library.boot_id()})


def internal_primary(boot=False):
  selection = prefs(boot)
  # The retired second-driving-model mode ran the selected small model as primary.
  return selection.get('primary', 'internal' if selection.get('assistant') is True else 'auto') == 'internal'


def failed_key(big):
  state = library.read_json(directory() / 'load-status.json')
  return state.get(str(big)) if state.get('boot') == library.boot_id() else None


# Keep diagnostics bounded and independent of exception text, paths and telemetry.
_FAILURE_CODES = {
  **{'watchdog_' + reason.lower().replace(' ', '_').replace('-', '_'): (f'chestnut power watchdog stopped worker ({reason.lower()})',)
     for reason in WATCHDOG_REASONS},
  'power_watchdog': ('chestnut power watchdog',),
  'usb_bridge': ('superspeed bridge', 'unstable bridge', 'usb bridge', 'usb amd backend', 'bulk out 0x', 'bulk in 0x'),
  'power_guard': ('powerfault', 'chestnut interlock:'),
  'pcie': ('pcie',),
  'memory': ('memoryerror', 'out of memory', 'cannot allocate memory'),
  'checksum': ('checksum mismatch',),
  'reference': ('compile-time reference', 'reference outputs'),
  'camera_pair': ('separate road and wide',),
  'camera_layout': ('unexpected nv12 camera layout',),
  'calibration': ('missing camera calibration',),
  'worker_busy': ('previous egpu worker is still exiting',),
  'runtime_assets': ('incorrect tinygrad runtime', 'no module named', 'no such file or directory'),
  'cadence': ('20 hz startup',),
  'nonfinite': ('model output not finite',),
  'gpu_runtime': ('amd runtime error', 'startup inference failed'),
  'timeout': ('timed out', 'timeouterror'),
  'worker_connection': ('worker response failed', 'brokenpipeerror', 'connectionreseterror'),
}


def failure_code(error):
  message = f'{type(error).__name__}: {error}'.lower()
  return next((code for code, patterns in _FAILURE_CODES.items() if any(p in message for p in patterns)), 'unknown')


def _inference_timing(pending, elapsed_ms):
  if type(pending) is bool and type(elapsed_ms) is int and 0 <= elapsed_ms <= 120_000:
    return {'before_first_output': pending, 'inference_elapsed_ms': elapsed_ms}
  return {}


def failure_info(key):
  state = library.read_json(directory() / 'load-status.json')
  if not key or state.get('boot') != library.boot_id() or state.get('True') != key:
    return {}
  stage, code = state.get('failure_stage'), state.get('failure_reason')
  if stage in ('load', 'inference') and code in (*_FAILURE_CODES, 'unknown'):
    timing = _inference_timing(state.get('before_first_output'), state.get('inference_elapsed_ms')) if stage == 'inference' else {}
    return dict(failure_stage=stage, failure_reason=code, **timing)
  return {}


def mark_load(big, failed, *, stage=None, reason=None, before_first_output=None, inference_elapsed_ms=None):
  try:
    with library.library_lock():
      path = directory() / 'load-status.json'
      state = library.read_json(path)
      if state.get('boot') != library.boot_id():
        state = {'boot': library.boot_id()}
      if big:
        state.pop('failure_stage', None)
        state.pop('failure_reason', None)
        state.pop('before_first_output', None)
        state.pop('inference_elapsed_ms', None)
        if failed and stage in ('load', 'inference') and reason in (*_FAILURE_CODES, 'unknown'):
          state.update(failure_stage=stage, failure_reason=reason)
          if stage == 'inference':
            state.update(_inference_timing(before_first_output, inference_elapsed_ms))
      if big and failed in ALPAMAYO_MODELS:
        state['lat2v_failure_ns'] = time.time_ns()
      library.atomic_json(path, {**state, str(big): failed})
  except OSError:
    pass


if __name__ == '__main__':
  freeze_boot()
