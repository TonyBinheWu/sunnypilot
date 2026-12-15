import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from openpilot.common.transformations.camera import DEVICE_CAMERAS
from openpilot.common.transformations.model import get_warp_matrix
from openpilot.sunnypilot.modeld_v2.foveation import CameraWarp, SENSORS
from openpilot.sunnypilot.modeld_v2.tw_runtime import FullViewInference
from openpilot.sunnypilot.modeld_v2.tw_view import IMAGE_BYTES, CameraSampler, side_view


def transforms(size, rpy):
  dc = DEVICE_CAMERAS[SENSORS[size]]
  return {name: get_warp_matrix(np.array(rpy, np.float32), cam.intrinsics, wide).astype(np.float32)
          for name, cam, wide in (('img', dc.fcam, False), ('big_img', dc.ecam, True))}


@pytest.mark.parametrize('size', SENSORS)
def test_live_sample_matches_replay(size):
  sampler = CameraSampler(*size)
  rng = np.random.default_rng(11)
  frames = {name: rng.integers(0, 256, sampler.length + 128, np.uint8) for name in ('img', 'big_img')}
  for rpy in ([0, 0, 0], [.01, -.02, .025], [0, 0, 0]):
    matrices = transforms(size, rpy)
    stock = CameraWarp(size, rpy, padded=True, expanded=False)
    expected = CameraWarp(size, rpy, padded=True, expanded=False, periphery=side_view)
    for _ in range(2):
      frames['big_img'] ^= 1
      out = sampler.sample(frames, matrices)
      np.testing.assert_array_equal(np.stack(list(out.values())), expected(*frames.values()))
      assert sum(x.nbytes for x in out.values()) == IMAGE_BYTES
      np.testing.assert_array_equal(sampler.maps[0], stock.indices[0])
      assert not np.array_equal(sampler.maps[1], stock.indices[1])
    matrices['img'].fill(0)
    with pytest.raises(ValueError):
      sampler.sample(frames, matrices)
    with pytest.raises(ValueError):
      sampler.sample(dict(frames, big_img=frames['big_img'][:100]), transforms(size, rpy))


def test_startup_budget(monkeypatch):
  from openpilot.sunnypilot.modeld_v2 import tw_runtime
  clock = [0.]
  monkeypatch.setattr(tw_runtime, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
  gpu = SimpleNamespace(error_state=SimpleNamespace(host=SimpleNamespace(view=lambda fmt: [0])))
  for duration in (.042, .055):
    def run(*args, duration=duration):
      clock[0] += duration
    probe = SimpleNamespace(sampler=SimpleNamespace(size=(1344, 760)), run=run)
    if duration < .05:
      FullViewInference.check_cadence(probe, {}, gpu)
    else:
      with pytest.raises(RuntimeError, match='20 Hz'):
        FullViewInference.check_cadence(probe, {}, gpu)


@pytest.mark.skipif(not os.getenv('ETCW_MODEL'), reason='requires original ETCW file')
def test_compact_graph_and_native_input_contract():
  from openpilot.common import sunny_models
  from openpilot.sunnypilot.modeld_v2.frame_fusion import frame_part
  from openpilot.sunnypilot.modeld_v2.helpers import read_parts

  path = Path(os.environ['ETCW_MODEL'])
  assert sunny_models.digest(path) == sunny_models.catalog()[sunny_models.ETCW_TW]['sha256']
  parts, extras = read_parts(str(path))
  raw, data = parts['run']
  header, blob = frame_part(None, parts, extras)['run']
  check = header['check']
  assert check['outputs'] == raw['check']['outputs']
  assert header['input_names'] == ['host', 'state_desire_q', 'state_feat_q', 'state_img_q']
  assert header['calls'][0]['kind'] == 'copy' and len(header['calls']) == 1 + len(raw['calls'])
  sample = blob[slice(*check['inputs'][0][1]['data'])]
  assert len(sample) == IMAGE_BYTES + 512 == header['inputs'][0]['numel']
  inputs = {k[0]: data[slice(*spec['data'])] for k, spec, _ in raw['check']['inputs']}
  for name, idx in [('desire', 128), ('traffic_convention', 256), ('action_t', 384), ('new_img', 512)]:
    assert sample[idx:idx+len(inputs[name])] == inputs[name]
  image_slot = next(x['slot'] for x in raw['inputs'] if x['name'] == 'new_img')
  for orig, merged in zip(raw['calls'], header['calls'][1:], strict=True):
    for src, dst in zip(orig['args'], merged['args'], strict=True):
      if src.get('input') == image_slot:
        assert dst['offset'] == 512 and dst['nbytes'] == IMAGE_BYTES and dst['buffer'] == len(header['buffers'])-1
