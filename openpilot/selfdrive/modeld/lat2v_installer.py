"""Resume an explicitly selected C4 lat2v installation across parking sessions."""
import time

from openpilot.common import device_inference as policy, sunny_models as sunny
from openpilot.selfdrive.alpamayo import carrot, install


def prepare_once(params, request):
  """Return seconds to the next check, or stop until the manager sees a new request."""
  request_id = request['id']
  mode = carrot.parking_mode(params)

  def current():
    return ((not policy.C4 or (policy.DIRECT_PPT.get(policy.direct_rating(), 0) >= 100 and not sunny.internal_primary()))
            and carrot.strictly_parked(params, mode) and sunny.lat2v_request().get('id') == request_id)

  if mode is None or not carrot.strictly_parked(params, mode, wait=True) or not current():
    return None
  if not install.ready():
    if not sunny.update_lat2v_request(request_id, 'preparing'):
      return None
    try:
      carrot.prepare_selection(current)
      if current() and not install.ready():
        raise ValueError('lat2v package preparation did not finish')
    except (OSError, ValueError, RuntimeError) as exc:
      if current():
        sunny.update_lat2v_request(request_id, 'retry_download', str(exc))
        return 60
      return None

  sunny.update_lat2v_request(request_id, 'saved', verified=lambda: carrot.strictly_parked(params, mode) and install.ready())
  return None


def main():
  from openpilot.common.params import Params
  params = Params()
  fallback_retry = 0.
  while True:
    # Prepare ETCW before the much larger lat2v download. A smaller confirmed
    # supply can use ETCW alone, without downloading an incompatible recipe.
    if policy.C4 and (sunny.internal_primary() or not policy.direct_rating()):
      return
    need_fallback = sunny.etcw_prepare_needed()
    if (not need_fallback or time.monotonic() < fallback_retry) and (request := sunny.lat2v_request()):
      if policy.C4 and policy.DIRECT_PPT.get(policy.direct_rating(), 0) < 100:
        return
      with sunny.installer_lock(blocking=True):
        delay = prepare_once(params, request)
      if delay is None and sunny.lat2v_request():
        return
      if delay is not None:
        time.sleep(delay)
      continue
    if not need_fallback:
      return
    mode = carrot.parking_mode(params)
    def allowed():
      return (mode is not None and (not policy.C4 or policy.direct_rating() is not None)
              and carrot.strictly_parked(params, mode) and sunny.key_for(True) == sunny.LAT2V and not sunny.internal_primary())
    if not allowed():
      return
    try:
      with sunny.installer_lock(blocking=True):
        if allowed():
          sunny.prepare_catalog_model(True, sunny.ETCW, allowed)
        if allowed():
          sunny.library.atomic_json(sunny.directory() / 'etcw-ready.json', {
            'sha256': sunny.catalog()[sunny.ETCW]['sha256'], 'mtime_ns': sunny.model_file(sunny.ETCW).stat().st_mtime_ns})
      if sunny.lat2v_request():
        continue
      return
    except (OSError, RuntimeError, ValueError):
      if not allowed():
        return
      # A failed cache mirror must not starve the selected lat2v package.
      if sunny.lat2v_request() and (not policy.C4 or policy.DIRECT_PPT.get(policy.direct_rating(), 0) >= 100):
        fallback_retry = time.monotonic() + 60
        continue
      time.sleep(60)


if __name__ == '__main__':
  main()
