"""Resume an explicitly selected C4 lat2v installation across parking sessions."""
import time

from openpilot.common import sunny_models as sunny
from openpilot.selfdrive.alpamayo import carrot, install


def prepare_once(params, request):
  """Return seconds to the next check, or stop until the manager sees a new request."""
  request_id = request['id']
  mode = carrot.parking_mode(params)

  def current():
    return carrot.strictly_parked(params, mode) and sunny.lat2v_request().get('id') == request_id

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
  while request := sunny.lat2v_request():
    delay = prepare_once(params, request)
    if delay is None:
      return
    time.sleep(delay)


if __name__ == '__main__':
  main()
