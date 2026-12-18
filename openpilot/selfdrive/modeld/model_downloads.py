"""Device-local files owned by each downloadable driving model."""
from contextlib import nullcontext
import shutil

from openpilot.common import big_model_catalog as library, internal_models, sunny_models as sunny
from openpilot.selfdrive.modeld import model_library


def _groups():
  groups = {}
  for _, key, name in sunny.model_items():
    if key == 'cd210':  # Shipped in the checkout.
      continue
    entry = sunny.catalog().get(key)
    identity = entry['sha256'] if entry else key
    groups.setdefault(identity, []).append((key, name))
  for group in groups.values():
    # Keep the source ID stable when a second menu label uses its installed file.
    group.sort(key=lambda row: any(k in sunny.catalog().get(row[0], {}) for k in ('source_key', 'weight_key')))
  return groups.values()


def _files(key):
  if key in sunny.catalog():
    return [sunny.model_file(key)]
  if key in internal_models.MODELS:
    compiled = internal_models.artifact(key, '.pkl')
    return [internal_models.artifact(key, '.onnx'), compiled, compiled.with_suffix('.pkl.chunkmanifest'),
            *compiled.parent.glob(compiled.name + '.chunk[0-9][0-9]of[0-9][0-9]')]
  if key in sunny.EDGE_MODELS:
    from openpilot.selfdrive.alpamayo import edge_c4
    return [edge_c4.path(key)]
  if key == sunny.LAT2V:
    # Leave overrides, diagnostics, replay outputs and user-provided files in place.
    base = library.storage() / 'lat2v'
    model = library.read_json(library.ROOT / 'openpilot/selfdrive/alpamayo/release.json')['model']
    return [base / name for name in ('installed', 'qualified', 'config.json', 'verified.json', 'runtime',
                                     'downloads', 'cache', 'subtitles')] + [base / 'models' / model]
  return model_library.paths(key)


def _protected():
  protected = model_library.protected_ids() | {library.DEFAULT, internal_models.active(), internal_models.pending()}
  for boot in (False, True):
    selection = sunny.prefs(boot)
    protected.update(selection.get(field) for field in ('small', 'big', 'drive_big') if isinstance(selection.get(field), str))
  if request := sunny.lat2v_request():
    protected.add(request.get('model', sunny.LAT2V))
  if protected.intersection(sunny.EDGE_MODELS):
    protected.add(sunny.LAT2V)
  if sunny.LAT2V in protected:
    protected.add(sunny.ETCW)  # Parked installer also maintains the same-boot fallback.
  return protected


def _checked_files(key):
  root = library.storage()
  files = _files(key)
  for path in files:
    try:
      safe = path.is_relative_to(root) and not root.is_symlink() and path.resolve() == root.resolve() / path.relative_to(root)
    except (OSError, RuntimeError):
      safe = False
    if not safe:
      raise ValueError('Invalid model cache path')
  return files


def downloaded():
  """Inventory is requested explicitly; scanning the lat2v runtime is off the status polling path."""
  protected = _protected()
  rows = []
  for group in _groups():
    key = group[0][0]
    try:
      files = _checked_files(key)
      if any(p.exists() for p in files):
        size = model_library.unique_bytes(files)
        rows.append({'id': key, 'names': [name for _, name in group], 'bytes': size,
                     'protected': any(k in protected for k, _ in group)})
    except (OSError, ValueError):
      continue  # A concurrent write or an unsafe path cannot hide other downloads.
  return rows


def remove_download(key, offroad):
  if not offroad():
    raise ValueError('Park before removing a model')
  group = next((group for group in _groups() if any(k == key for k, _ in group)), None)
  if group is None:
    raise ValueError('Unknown downloadable model')
  keys = {k for k, _ in group}
  worker = sunny.installer_lock(blocking=False) if keys & {*sunny.ALPAMAYO_MODELS, sunny.ETCW} else nullcontext()
  # Same lock order as selection. Recheck live state and all aliases under the writers' locks.
  with sunny.choice_lock(), worker, library.library_lock(), model_library.delivery_lock():
    if _protected() & keys:
      raise ValueError('Model is used by this boot, the next boot or a fallback')
    files = _checked_files(key)
    for path in files:
      if not offroad():
        raise ValueError('Offroad state changed')
      if path.is_dir():
        shutil.rmtree(path)
      else:
        path.unlink(missing_ok=True)
    for k in keys:
      model_library._SIZES.pop(k, None)
