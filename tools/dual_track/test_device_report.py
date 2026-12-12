import json

import pytest
import zstandard

from .device_report import MAX_COMPRESSED, report
from .log_report import CameraTiming
from .test_log_report import sample


class Reply:
  def __init__(self, payload, status=200):
    self.data = payload if type(payload) is bytes else json.dumps(payload).encode()
    self.status_code = status
    self.headers = {'Content-Length': str(len(self.data))}

  def __enter__(self):
    return self

  def __exit__(self, *args):
    pass

  def iter_content(self, size):
    yield self.data[:10]
    yield self.data[10:]


class Device:
  def __init__(self):
    self.calls = []
    parked = {'library': {'selector': {'offroad': True}}, 'engaged': False}
    self.responses = [Reply(parked), Reply({'routes': [{'route': 'unit-test'}]}),
                      Reply({'route': 'unit-test', 'segments': ['unit-test--3']}), Reply(parked),
                      Reply(zstandard.compress(sample(1)))]

  def get(self, url, **kwargs):
    assert kwargs['allow_redirects'] is False and kwargs['stream'] and kwargs['timeout']
    assert url.startswith('http://192.168.2.20:7000/api/')
    self.calls.append(url)
    return self.responses[len(self.calls)-1]


@pytest.mark.parametrize('address', ['0.0.0.0', '127.0.0.1', '169.254.1.1', '8.8.8.8', '192.168.1.1:8080', 'localhost'])
def test_reject_non_lan_without_any_get(address):
  device = Device()
  with pytest.raises(ValueError):
    report(device, address)
  assert not device.calls


@pytest.mark.parametrize('fault', ['engaged', 'started', 'redirect', 'wrong_route', 'oversized', 'short', 'ok'])
def test_offroad_read_is_bounded_and_never_fetches_video(fault):
  device = Device()
  if fault == 'started':
    device.responses[3] = Reply({'library': {'selector': {'offroad': False}}, 'engaged': False})
  elif fault == 'engaged':
    device.responses[0] = Reply({'library': {'selector': {'offroad': True}}, 'engaged': True})
  elif fault == 'wrong_route':
    device.responses[2] = Reply({'route': 'unit-test', 'segments': ['../other--1']})
  elif fault == 'redirect':
    device.responses[4].status_code = 302
  elif fault in ('oversized', 'short'):
    device.responses[4].headers['Content-Length'] = str(MAX_COMPRESSED + int(fault == 'oversized'))
  if fault == 'ok':
    stats = report(device, '192.168.2.20')
    assert stats['valid_by_source'] == {'usbGpu': 1}
    assert 'unit-test' not in json.dumps(stats)
    assert device.calls[-1].endswith('/dashcam/replay-source/unit-test--3/rlog')
  else:
    with pytest.raises(ValueError):
      report(device, '192.168.2.20')
    if fault in ('started', 'engaged', 'wrong_route'):
      assert len(device.calls) < 5
  assert not any('video' in call for call in device.calls)


def test_cadence_keeps_relative_exposure_times_and_rejects_holes():
  camera = CameraTiming()
  for idx in range(4):
    stamp = 1_000_000_000 + idx * 50_000_000
    camera.streams['roadCameraState'][idx] = (stamp-10, stamp, stamp + 2_000_000)
    camera.streams['wideRoadCameraState'][idx+1] = (stamp-5, stamp+5, stamp + 3_000_000)
    camera.models.append((idx, idx+1, stamp, stamp+20_000_000, 15_000_000))
  slots = camera.cadence(4)
  assert slots[0] == (0, -3_000_010, -3_000_000, -3_000_005, -2_999_995)
  assert slots[-1][0] == 150_000_000
  camera.models.pop(1)
  with pytest.raises(ValueError, match='discontinuous'):
    camera.cadence(3)
  with pytest.raises(ValueError):
    camera.cadence(1001)
