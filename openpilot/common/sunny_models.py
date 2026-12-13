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

from openpilot.common import big_model_catalog as library
from openpilot.common import device_inference as policy
from openpilot.common.device_inference import STANDARD_ONLY
from openpilot.common.model_download import copy_download, notify

# Plain kernels retain their build metadata. The loader uses the tinygrad submodule
# paired with sunnypilot modeld_v2 at abada631, which reads both catalog generations.
LAT2V = 'lat2v'
ETCW = 'sunny-28-24-b42fec8f40'
ETCW_REVISION = 2
ETCW_CHOICE = f'{ETCW}-r{ETCW_REVISION}'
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


def versioned_label(label, revision):
  family, separator, attribution = label.partition('(')
  return f'{family.rstrip()}-{revision}{separator}{attribution}'


@lru_cache(maxsize=1)
def catalog():
  entries = json.loads((library.DIRECTORY / 'sunnypilot.json').read_bytes())
  entries[ETCW_CHOICE] = {**entries[ETCW], 'name': versioned_label(LAT2V_NAME, ETCW_REVISION), 'source_key': ETCW}
  return entries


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


def install_runtime(offroad, progress=None):
  target = runtime()
  if (target / 'tinygrad/__init__.py').is_file():
    return
  ref, sha = RUNTIME_REF, RUNTIME_SHA
  archive = directory() / (ref + '.zip')
  download('https://codeload.github.com/sunnypilot/tinygrad/zip/' + ref, sha, archive, offroad, 25 << 20, progress, 'tinygrad.zip')
  notify(progress, 'installing', 'tinygrad')
  prefix = f'tinygrad-{ref}/'
  with tempfile.TemporaryDirectory(dir=directory()) as tmp:
    dest = Path(tmp) / 'runtime'
    with zipfile.ZipFile(archive) as z:
      for info in z.infolist():
        if info.is_dir() or not info.filename.startswith(prefix + 'tinygrad/'):
          continue
        if not offroad():
          raise ValueError('Installation interrupted')
        out = dest / info.filename.removeprefix(prefix)
        if not out.resolve().is_relative_to(dest.resolve()):
          raise ValueError('Invalid runtime path')
        out.parent.mkdir(exist_ok=True, parents=True)
        with z.open(info) as src, out.open('wb') as dst:
          shutil.copyfileobj(src, dst)
    if not (dest / 'tinygrad/__init__.py').is_file():
      raise ValueError('Missing tinygrad runtime')
    try:
      dest.rename(target)
    except OSError:
      if not (target / 'tinygrad/__init__.py').is_file():
        raise


def prefs(boot=False):
  value = library.read_json(directory() / ('boot.json' if boot else 'selection.json'))
  if boot and value.get('boot') != library.boot_id():
    return {}
  return value


def key_for(big, boot=False):
  selection = prefs(boot)
  if big and not boot and lat2v_request(selection):
    return LAT2V
  key = selection.get('drive_big', selection.get('big')) if big and boot else selection.get('big' if big else 'small')
  if big and key == LAT2V:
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
  if isinstance(request, dict) and isinstance(request.get('id'), str) and request.get('state') in (
      'queued', 'preparing', 'waiting_egpu', 'waiting_recordings', 'retry_download', 'failed'):
    return request
  return {}


def lat2v_install_status(park_block):
  request = lat2v_request()
  if not request:
    return {}
  state = request['state']
  result = {k: request[k] for k in ('state', 'detail') if k in request}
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


def queue_lat2v():
  from openpilot.selfdrive.alpamayo.install import ready
  with library.library_lock():
    selection = prefs()
    # An explicit choice of lat2v requests its eGPU planner. Apply the role
    # together with the selection; later manual role changes still take precedence.
    prefer_external = selection.get('primary') != 'auto'
    if ready():
      if prefer_external or 'lat2v_install' in selection or selection.get('big') != LAT2V:
        selection.pop('lat2v_install', None)
        library.atomic_json(directory() / 'selection.json', {**selection, 'big': LAT2V, 'primary': 'auto'})
      return {}
    request = lat2v_request(selection)
    if not request or request['state'] == 'failed':
      request = {'id': uuid.uuid4().hex, 'state': 'queued'}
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
      selection['big'] = LAT2V
    else:
      request = {'id': request_id, 'state': state}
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
  install_runtime(offroad, progress)
  for name, (sha, size) in WARPS.items():
    if name.startswith('big_') == big:
      path = warp_directory() / name
      notify(progress, 'verifying', name)
      if not path.is_file() or digest(path) != sha:
        notify(progress, 'connecting', name)
        download(warp_url(sha, size), sha, path, offroad, size, progress, name, size)
  download(entry['url'], entry['sha256'], model_file(key), offroad, 3 << 30, progress, entry['name'])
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
          + [(True, LAT2V, LAT2V_NAME)]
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
  if started or STANDARD_ONLY or (policy.C4 and (not policy.direct_rating() or internal_primary())):
    return False
  request = lat2v_request()
  if request and policy.C4 and policy.DIRECT_PPT.get(policy.direct_rating(), 0) < 100:
    request = None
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
  return key_for(True) == LAT2V and not internal_primary() and not etcw_cached()


def choose_drive_fallback():
  """Choose once before drive processes start; never swap GPU workers mid-drive."""
  if prefs(True).get('big') != LAT2V:
    return
  with library.library_lock():
    boot = prefs(True)
    if boot.get('big') != LAT2V or internal_primary(True):
      return
    failure = library.read_json(directory() / 'load-status.json')
    token = failure.get('lat2v_failure_ns') if failure.get('True') == LAT2V else None
    from openpilot.selfdrive.alpamayo.install import accessory_ready
    if policy.C4 and not accessory_ready() and etcw_cached():
      # A compatible, verified ETCW cache can run while lat2v is pending or
      # requires more power. Never rewrite the user's saved preference.
      boot['drive_big'] = ETCW
    elif token and token != failure.get('consumed_failure') and etcw_cached():
      boot['drive_big'] = ETCW
      library.atomic_json(directory() / 'load-status.json', {**failure, 'consumed_failure': token})
    elif not boot.pop('drive_big', None):
      return
    library.atomic_json(directory() / 'boot.json', boot)
  _lat2v_session_ready.cache_clear()


@lru_cache(maxsize=1)
def _lat2v_session_ready():
  from openpilot.selfdrive.alpamayo.install import accessory_ready
  return key_for(True, boot=True) == LAT2V and not internal_primary(boot=True) and lat2v_supported() and accessory_ready()


def lat2v_enabled(started, _params, CP):
  if not started:
    # A parked install can complete between drives on the same boot.
    _lat2v_session_ready.cache_clear()
    return False
  from openpilot.selfdrive.modeld.egpu_power_guard import TRIP
  if CP.notCar or (policy.C4 and TRIP.exists()) or not _lat2v_session_ready():
    return False
  from openpilot.system.hardware.usbgpu import get_usbgpu_device
  bridge = get_usbgpu_device()
  if policy.C4 and bridge:
    from openpilot.common.chestnut_usb import is_current_usbgpu_firmware
    if not is_current_usbgpu_firmware(bridge.product):
      return False
  return bridge is not None and bridge.speed_mbps >= 5000


def choose_model(big, key, offroad, progress=None, *, params=None):
  from openpilot.common import internal_models as internal
  with choice_lock():
    if key == LAT2V:
      if not big:
        raise ValueError('lat2v requires the external GPU')
      if not lat2v_supported():
        raise ValueError('lat2v requires a comma four')
      if params is None:
        from openpilot.common.params import Params
        params = Params()
      if not offroad() or not params.get_bool('IsOffroad') or params.get_bool('IsOnroad') or params.get_bool('IsEngaged'):
        raise Lat2vParkedError(lat2v_park_block(params) or 'offroad')
      return queue_lat2v()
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
      if pending or selection.get('big') == LAT2V:
        from openpilot.selfdrive.alpamayo.install import ready
        supported = lat2v_supported()
        installed = supported and ready()
        if pending and installed:
          selection.pop('lat2v_install')
          selection['big'] = LAT2V
          library.atomic_json(directory() / 'selection.json', selection)
        elif supported and pending.get('state') in ('failed', 'waiting_recordings', 'waiting_egpu'):
          # Older releases waited for a GPU replay. Resume the original selection as a package install.
          selection['lat2v_install'] = {'id': pending['id'], 'state': 'queued'}
          library.atomic_json(directory() / 'selection.json', selection)
        elif supported and not pending and not installed:
          selection['lat2v_install'] = {'id': uuid.uuid4().hex, 'state': 'queued'}
          library.atomic_json(directory() / 'selection.json', selection)
        # Freeze the requested model, not the state of the parked installer. A missing
        # big key selects the independent legacy eGPU catalog (often N16).
        if supported:
          selection['big'] = LAT2V
        elif selection.get('big') == LAT2V:
          selection.pop('big')
      selection.pop('lat2v_install', None)
      library.atomic_json(directory() / 'boot.json', {**selection, 'boot': library.boot_id()})


def internal_primary(boot=False):
  # Keep saved choices, including a pending download, when direct power is unconfirmed.
  if boot and STANDARD_ONLY:
    return True
  if boot and policy.C4:
    from openpilot.selfdrive.modeld.egpu_power_guard import power_limit
    if not power_limit():
      return True
  selection = prefs(boot)
  # The retired second-driving-model mode ran the selected small model as primary.
  return selection.get('primary', 'internal' if selection.get('assistant') is True else 'auto') == 'internal'


def failed_key(big):
  state = library.read_json(directory() / 'load-status.json')
  return state.get(str(big)) if state.get('boot') == library.boot_id() else None


def mark_load(big, failed):
  try:
    with library.library_lock():
      path = directory() / 'load-status.json'
      state = library.read_json(path)
      if state.get('boot') != library.boot_id():
        state = {'boot': library.boot_id()}
      if big and failed == LAT2V:
        state['lat2v_failure_ns'] = time.time_ns()
      library.atomic_json(path, {**state, str(big): failed})
  except OSError:
    pass


if __name__ == '__main__':
  freeze_boot()
