import threading
import time

from openpilot.common import big_model_catalog as external
from openpilot.common import internal_models as internal
from openpilot.common import sunny_models as sunny
from openpilot.selfdrive.ui.lib import fusion_preview
from openpilot.system.ui.lib.multilang import tr


LAT2V_INSTALL_TEXT = {
  'queued': 'Queued for download',
  'waiting_offroad': 'Queued · waiting for ignition off or confirmed parked mode',
  'preparing': 'Preparing model on C4',
  'retry_download': 'Download interrupted · will retry',
  'waiting_egpu': 'Downloaded · waiting for powered 5 Gbps Chestnut',
  'waiting_recordings': 'Waiting for synchronized road and wide-camera recordings',
  'verifying_gpu': 'Verifying on eGPU',
  'failed': 'Verification failed · select to retry',
}

LAT2V_REPLAY_TEXT = {
  'scan': 'Checking paired recordings', 'load': 'Loading model on eGPU', 'warmup': 'Warming up GPU inference',
  'predict': 'Checking recorded trajectories', 'finish': 'Finishing GPU replay',
}


class ModelChoices:
  def __init__(self, offroad, params):
    self.offroad = offroad
    self.params = params
    # During an update the previous native Params module may still be loaded.
    self.has_fidx = not hasattr(params, 'all_keys') or any(k in ('ModelFidx', b'ModelFidx') for k in params.all_keys())
    self.items = sunny.model_items()
    dual = next((i for i, (_, key, _) in enumerate(self.items) if key == sunny.ETCW_DUAL), -1)
    self.items.insert(dual + 1, (True, fusion_preview.KEY, tr("Fusion TW v2 · Test only")))
    self.preview_status = "Test coefficients"
    self.query = ""
    self.visible_models = set()
    self.group = 0
    self.managing = False
    self.downloads = {}
    self.reading_downloads = False
    self.download_error = False
    self._filter()
    self.busy = False
    self.error = self.error_detail = None
    self.park_error = False
    self.lat2v_block = None
    self.lat2v_install = {}
    self.lat2v_supported = sunny.lat2v_supported()
    self.next_role = 0.
    self.role_value = ""
    self.next_refresh = 0.
    self.active = self.pending = (None, None)
    self.failed = False

  @staticmethod
  def category(big, key):
    if key == fusion_preview.KEY:
      return tr("Offline only")
    return tr("External") if big else tr("Internal")

  def status(self, big, key):
    if key == fusion_preview.KEY:
      if not self._confirmed_offroad():
        return tr("Park to test")
      return tr(self.preview_status)
    if self.managing:
      row = self.downloads.get(key)
      if not row:
        return ""
      action = tr("In use or reserved") if row['protected'] else tr("Delete download")
      return f"{row['bytes'] / 1048576:.1f} MiB · {action}"
    if time.monotonic() >= self.next_refresh:
      self.next_refresh = time.monotonic() + 2
      self.load_errors = (sunny.failed_key(False), sunny.failed_key(True))
      self.active = tuple(sunny.key_for(bool(b), True) or default for b, default in enumerate((internal.active(), external.effective_id())))
      self.pending = tuple(sunny.key_for(bool(b)) or default for b, default in enumerate((internal.pending(), external.preferences()['selected'])))
      self.failed = bool(internal.state().get('failed'))
      self.edge_shadow = sunny.edge_shadow_only(self.active[1])
      self.lat2v_block = sunny.lat2v_park_block(self.params)
      self.lat2v_install = sunny.lat2v_install_status(self.lat2v_block)
    if key in sunny.ALPAMAYO_MODELS:
      if not self.lat2v_supported:
        return tr("Requires a comma four")
      if self.lat2v_install.get('model', sunny.LAT2V) == key and (state := self.lat2v_install.get('state')):
        label = tr(LAT2V_INSTALL_TEXT[state])
        if self.lat2v_block and (state == 'waiting_egpu' or (state == 'waiting_offroad' and self.lat2v_block != 'offroad')):
          label += ' · ' + tr(sunny.LAT2V_PARK_MESSAGES[self.lat2v_block])
        if previous := self.lat2v_install.get('previous_state'):
          label += ' · ' + tr(LAT2V_INSTALL_TEXT[previous])
        if detail := self.lat2v_install.get('detail'):
          return f"{label} · {detail}"
        progress = self.lat2v_install.get('progress', {})
        if progress.get('stage') in LAT2V_REPLAY_TEXT:
          label += ' · ' + tr(LAT2V_REPLAY_TEXT[progress['stage']])
          if progress.get('count'):
            label += f" {progress['completed']}/{progress['count']}"
          return label
        if progress.get('phase') == 'downloading' and progress.get('total'):
          return f"{label} · {100 * progress['received'] // progress['total']}%"
        return label
    if key in sunny.ALPAMAYO_MODELS and self.park_error and self.error == (big, key):
      return tr(sunny.LAT2V_PARK_MESSAGES[self.lat2v_block]) if self.lat2v_block else tr("Select again")
    if self.error == (big, key):
      return self.error_detail or tr("Selection failed")
    if self.busy == (big, key):
      return tr("Preparing…")
    if not big and self.failed and self.pending[0] == key and self.active[0] != key:
      return tr("Build failed")
    if self.active[big] == key and self.load_errors[big] == key:
      return tr("Load failed")
    if self.active[big] == key:
      if key in sunny.EDGE_MODELS and self.edge_shadow:
        return tr("Evaluation only · Parked replay required")
      return tr("This boot")
    if self.pending[big] == key:
      return tr("Next boot")
    if key in sunny.ALPAMAYO_MODELS and self.lat2v_block:
      return tr(sunny.LAT2V_PARK_MESSAGES[self.lat2v_block])
    return tr("Select")

  def next_group(self):
    self.group = (self.group + 1) % 4
    self._filter()

  def set_query(self, text):
    self.query = text.strip()[:64]
    self._filter()

  def _filter(self):
    query = self.query.casefold()
    catalog = sunny.catalog().keys() | {fusion_preview.KEY}
    downloads = self.downloads if self.managing else None
    self.visible_models = {(big, key) for big, key, name in self.items
                           if (key in downloads if downloads is not None else
                               self.group == 0 or self.group == (2 + int(big) if key in catalog else 1))
                           and (query in name.casefold() or query in key.casefold() or
                                (downloads is not None and any(query in n.casefold() for n in downloads[key]['names'])))}

  def toggle_downloads(self):
    if self.busy or self.reading_downloads:
      return
    self.managing = not self.managing
    self.download_error = False
    self.query = ""
    self._filter()
    if self.managing:
      self.refresh_downloads()

  def refresh_downloads(self):
    from openpilot.selfdrive.modeld.model_downloads import downloaded
    self.reading_downloads = True
    def run():
      try:
        self.downloads = {row['id']: row for row in downloaded()}
      except (ValueError, OSError):
        self.downloads = {}
        self.download_error = True
      finally:
        self._filter()
        self.reading_downloads = False
    threading.Thread(target=run, name='download-inventory', daemon=True).start()

  def management_text(self):
    if self.download_error:
      return tr("Could not manage downloads")
    if self.reading_downloads:
      return tr("Reading downloads…")
    return tr("Back to model selection") if self.managing else tr("Open")

  def download_name(self, key):
    return " / ".join(self.downloads[key]['names'])

  def remove(self, big, key):
    if not self.managing or not self.can_choose(key):
      return
    from openpilot.selfdrive.modeld.model_downloads import remove_download
    self.busy, self.download_error = (big, key), False
    def run():
      try:
        remove_download(key, self._confirmed_offroad)
      except (ValueError, OSError):
        self.download_error = True
      finally:
        self.refresh_downloads()
        self.busy = False
    threading.Thread(target=run, name='remove-model-download', daemon=True).start()

  def _confirmed_offroad(self):
    return (self.offroad() and self.params.get_bool('IsOffroad') and not self.params.get_bool('IsOnroad')
            and not self.params.get_bool('IsEngaged'))

  def fidx_label(self):
    return f"{sunny.model_fidx(self.params)} s" if self.has_fidx else "—"

  def next_fidx(self):
    if self.has_fidx and self._confirmed_offroad():
      self.params.put("ModelFidx", sunny.model_fidx(self.params) % 6 + 1, block=True)

  def group_text(self):
    return (tr("All models"), "carrot-wip", tr("sunnypilot small models"), tr("sunnypilot large models"))[self.group]

  def includes(self, big, key):
    return (big, key) in self.visible_models

  def can_choose(self, key):
    if key == fusion_preview.KEY:
      return not self.managing and not self.busy and self._confirmed_offroad()
    if self.managing:
      return (not self.busy and not self.reading_downloads and key in self.downloads and
              not self.downloads[key]['protected'] and self._confirmed_offroad())
    return self.offroad() and not self.busy and (key not in sunny.ALPAMAYO_MODELS or
           (self.lat2v_supported and self.lat2v_block in (None, 'forced_offroad')))

  def _check_preview(self):
    try:
      fusion_preview.check(self._confirmed_offroad)
      self.preview_status = "Coefficients OK"
    except OSError:
      self.preview_status = "Download failed · retry"
    except Exception:
      self.preview_status = "Test failed · retry"
    finally:
      self.busy = False

  def choose(self, big, key):
    if self.managing or not self.can_choose(key):
      return
    if key == fusion_preview.KEY:
      self.busy = (big, key)
      self.preview_status = "Checking coefficients"
      threading.Thread(target=self._check_preview, name='fusion-coefficient-check', daemon=True).start()
      return
    self.busy, self.error, self.error_detail = (big, key), None, None
    self.park_error = False
    def run():
      try:
        sunny.choose_model(big, key, self.offroad, params=self.params)
      except Exception as exc:
        self.park_error = isinstance(exc, sunny.Lat2vParkedError)
        self.error_detail = str(exc) if key in sunny.ALPAMAYO_MODELS and isinstance(exc, ValueError) else None
        self.error = (big, key)
      finally:
        self.next_refresh = 0.
        self.busy = False
    threading.Thread(target=run, name='model-selection', daemon=True).start()

  def toggle_primary(self):
    if self.offroad() and not self.busy:
      try:
        sunny.set_primary('auto' if sunny.internal_primary() else 'internal', self.offroad)
      except (OSError, ValueError):
        return
      self.next_role = 0.

  def primary_text(self):
    now = time.monotonic()
    if now >= self.next_role:
      self.next_role = now + 1.
      self.role_value = tr("Internal small model") if sunny.internal_primary() else tr("Prefer external large model")
    return self.role_value
