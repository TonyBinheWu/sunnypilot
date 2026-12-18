"""Resume an explicitly selected C4 lat2v installation across parking sessions."""
import time

from openpilot.common import sunny_models as sunny
from openpilot.selfdrive.alpamayo import carrot, install


def prepare_once(params, request):
  """Return seconds to the next check, or stop until the manager sees a new request."""
  request_id = request['id']
  key = request.get('model', sunny.LAT2V)
  mode = carrot.parking_mode(params)

  def current():
    return carrot.strictly_parked(params, mode) and sunny.lat2v_request().get('id') == request_id

  if mode is None or not carrot.strictly_parked(params, mode, wait=True) or not current():
    return None
  if not sunny.lat2v_ready(key):
    if not sunny.update_lat2v_request(request_id, 'preparing'):
      return None
    try:
      if not install.ready():
        carrot.prepare_selection(current)
      if current() and key in sunny.EDGE_MODELS:
        from openpilot.selfdrive.alpamayo import edge_c4
        edge_c4.install_head(current, key)
      if current() and not sunny.lat2v_ready(key):
        raise ValueError('lat2v package preparation did not finish')
    except (OSError, ValueError, RuntimeError) as exc:
      if current():
        sunny.update_lat2v_request(request_id, 'retry_download', str(exc))
        return 60
      return None

  sunny.update_lat2v_request(request_id, 'saved', verified=lambda: carrot.strictly_parked(params, mode) and sunny.lat2v_ready(key))
  return None


def main():
  from openpilot.common.params import Params
  params = Params()
  while True:
    if request := sunny.lat2v_request():
      with sunny.installer_lock(blocking=True):
        delay = prepare_once(params, request)
      if delay is None and sunny.lat2v_request():
        return
      if delay is not None:
        time.sleep(delay)
      continue
    if not sunny.etcw_prepare_needed():
      return
    mode = carrot.parking_mode(params)
    def allowed():
      return mode is not None and carrot.strictly_parked(params, mode) and sunny.key_for(True) in sunny.ALPAMAYO_MODELS and not sunny.internal_primary()
    if not allowed():
      return
    try:
      with sunny.installer_lock(blocking=True):
        if allowed():
          sunny.prepare_catalog_model(True, sunny.ETCW, allowed)
        if allowed():
          sunny.library.atomic_json(sunny.directory() / 'etcw-ready.json', {
            'sha256': sunny.catalog()[sunny.ETCW]['sha256'], 'mtime_ns': sunny.model_file(sunny.ETCW).stat().st_mtime_ns})
      return
    except (OSError, RuntimeError, ValueError):
      if not allowed():
        return
      time.sleep(60)


if __name__ == '__main__':
  main()
