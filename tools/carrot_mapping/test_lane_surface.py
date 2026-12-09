from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest  # noqa: TID251 - also runs with the isolated replay Python without pytest.

import numpy as np

from .lane_surface import Exposure, MaskGeometry, PAINT_CLASSES, PaintMask, sample_lane_surface
from .replay_lane_surface import replay_surfaces


def event(name, value, stamp=2_000_000_000):
  return NS(valid=True, which=lambda: name, logMonoTime=stamp, **{name: value})


class TestLaneSurface(unittest.TestCase):
  def setUp(self):
    self.e = Exposure('record-1', 'road', 12, 900_000_000, (1344, 760))
    self.g = MaskGeometry((0, 0, 1344, 760), (128, 64), (0, 0, 128, 64))
    self.cam = event('roadCameraState', NS(sensor='os04c10', frameId=12, timestampEof=self.e.eof_ns))
    self.cal = event('liveCalibration', NS(calStatus='calibrated', rpyCalib=[0, 0, 0], wideFromDeviceEuler=[0, 0, 0]))
    self.dev = event('deviceState', NS(deviceType='mici'))
    x = [float(i) for i in range(33)]
    lines = [NS(x=x, y=[v] * 33, z=[1.2] * 33) for v in (-3, -1, 1, 3)]
    self.m = event(
      'modelV2', NS(frameId=12, frameIdExtra=12, timestampEof=self.e.eof_ns, visionCameraInputs='roadWide', laneLines=lines, laneLineProbs=[1.0, 1.0, 1.0, 1.0])
    )
    self.ids = np.zeros((64, 128), np.uint8)
    self.confidence = np.ones_like(self.ids, dtype='float32')
    self.mask = PaintMask(self.e, self.g, PAINT_CLASSES, self.ids, self.confidence)

  def sample(self, mask=True):
    return sample_lane_surface(self.e, self.g, self.m, self.cam, self.cal, self.dev, self.mask if mask else None)

  def test_native_projection_and_frustum(self):
    result = self.sample(False)
    self.assertEqual(result['mask_reason'], 'no_mask')
    left, right = result['lanes'][1:3]
    l = next(s for s in left['samples'] if s['point'] == 10)
    r = next(s for s in right['samples'] if s['point'] == 10)
    self.assertEqual(l['xy'], (53, 43))
    self.assertEqual(r['xy'], (74, 43))
    self.assertTrue(left['counts']['outside_camera'] and left['counts']['invalid_or_behind'])
    self.assertGreater(left['counts']['in_roi'], left['unique_cells'])
    self.assertEqual(left['unknown'], left['unique_cells'])

  def test_label_ids_follow_artifact_order_and_unknown(self):
    order = PAINT_CLASSES[::-1]
    self.ids[:] = order.index('double_white')
    self.mask = replace(self.mask, labels=order)
    x, y = self.sample(False)['lanes'][1]['samples'][0]['xy']
    self.ids[y, x] = 255
    self.confidence[43, 53] = 0.1
    self.m.modelV2.laneLineProbs[0] = 0.3
    result = self.sample()
    self.assertFalse(result['lanes'][0]['labels'])
    lane = result['lanes'][1]
    self.assertGreaterEqual(lane['unknown'], 2)
    self.assertEqual(lane['labels'], {'double_white': lane['unique_cells'] - lane['unknown']})
    for i, label in enumerate(PAINT_CLASSES):
      self.ids[:] = i
      self.mask = replace(self.mask, labels=PAINT_CLASSES)
      self.assertIn(label, self.sample()['lanes'][2]['labels'])

  def test_roi_stretch_and_padding_are_not_labels(self):
    g = MaskGeometry((10, 20, 50, 40), (128, 64), (15, 7, 115, 57))
    self.assertEqual(g.cell(9.5, 19.5), (15, 7))
    self.assertEqual(g.cell(49.49, 39.49), (114, 56))
    self.assertIsNone(g.cell(49.5, 39.5))
    self.g = g
    self.assertEqual(self.sample()['mask_reason'], 'mask_exposure_or_geometry_mismatch')
    self.assertTrue(all(x['unique_cells'] == 0 for x in self.sample()['lanes']))

  def test_stale_or_mismatched_provenance(self):
    for changed in (
      replace(self.e, frame_id=13),
      replace(self.e, recording='other'),
      replace(self.e, lens='wide'),
      replace(self.e, eof_ns=self.e.eof_ns - 1),
      replace(self.e, source_size=(1928, 1208)),
    ):
      self.mask = replace(self.mask, exposure=changed)
      self.assertEqual(self.sample()['mask_reason'], 'mask_exposure_or_geometry_mismatch')
    self.cal.logMonoTime = self.cam.logMonoTime + 1
    self.assertEqual(self.sample()['reason'], 'stale_metadata')
    self.cal.logMonoTime = self.cam.logMonoTime
    self.m.modelV2.timestampEof -= 1
    self.assertEqual(self.sample()['reason'], 'exposure_mismatch')

  def test_wide_correction_and_sensor_are_per_frame(self):
    self.e = replace(self.e, lens='wide', frame_id=15, eof_ns=self.e.eof_ns + 65_000)
    self.cam = event('wideRoadCameraState', NS(sensor='os04c10', frameId=15, timestampEof=self.e.eof_ns))
    self.m.modelV2.frameIdExtra = 15
    x0 = next(s['xy'][0] for s in self.sample(False)['lanes'][1]['samples'] if s['point'] == 6)
    self.cal.liveCalibration.wideFromDeviceEuler = [0, 0, 0.2]
    x1 = next(s['xy'][0] for s in self.sample(False)['lanes'][1]['samples'] if s['point'] == 6)
    self.assertGreater(x1, x0)
    self.cam.wideRoadCameraState.sensor = 'ox03c10'
    self.assertEqual(self.sample(False)['reason'], 'invalid_calibration')
    self.cam.valid = False
    self.assertEqual(self.sample(False)['reason'], 'missing_or_invalid_event')

  def test_incompatible_mask_contract_or_confidence(self):
    self.mask = replace(self.mask, labels=('background', 'road', 'curb', 'marking'))
    self.assertEqual(self.sample()['mask_reason'], 'invalid_mask_contract')
    self.mask = replace(self.mask, labels=PAINT_CLASSES)
    self.confidence[:] = np.nan
    self.assertTrue(all(lane['unknown'] == lane['unique_cells'] for lane in self.sample()['lanes']))

  def test_unique_support_includes_unknown_pixels(self):
    self.ids[:] = 255
    cells = [s['xy'] for s in self.sample()['lanes'][1]['samples']]
    n = len(cells)
    count = int(np.ceil(0.60 * n))
    for x, y in cells[: count - 1]:
      self.ids[y, x] = PAINT_CLASSES.index('double_yellow')
    lane = self.sample()['lanes'][1]
    self.assertIsNone(lane['supported_class'])
    self.assertAlmostEqual(lane['unknown_fraction'], 1 - (count - 1) / n)
    x, y = cells[count - 1]
    self.ids[y, x] = PAINT_CLASSES.index('double_yellow')
    lane = self.sample()['lanes'][1]
    self.assertEqual(lane['supported_class'], 'double_yellow')
    self.assertAlmostEqual(lane['label_support']['double_yellow'], count / n)
    self.ids[:] = 0
    self.assertIsNone(self.sample()['lanes'][1]['supported_class'])

  def test_saved_dsp_npz_requires_exact_completed_result(self):
    identity = {
      'recording': self.e.recording,
      'camera': self.e.lens,
      'source_size': self.e.source_size,
      'source_frame_id': self.e.frame_id,
      'source_eof_ns': self.e.eof_ns,
      'model_sha256': '1' * 64,
      'output_name': 'probability',
    }
    ready = dict(identity, status='ready', task='paint', mask='paint-12.npz', backend='snpe-dsp')
    with TemporaryDirectory() as d:
      path = Path(d) / ready['mask']
      np.savez(path, **identity, labels=PAINT_CLASSES, label_ids=self.ids, confidence=self.confidence, roi=self.g.roi, content_roi=self.g.content_roi)
      self.mask = PaintMask.from_npz(path, ready)
      result = self.sample()
      self.assertEqual(result['mask_model_sha256'], identity['model_sha256'])
      self.assertEqual(result['mask_output_name'], 'probability')
      for field, val in [
        ('status', 'late_result'),
        ('recording', 'other'),
        ('model_sha256', '2' * 64),
        ('source_eof_ns', self.e.eof_ns + 1),
        ('output_name', 'other'),
        ('mask', 'paint-13.npz'),
      ]:
        with self.subTest(field=field), self.assertRaises(ValueError):
          PaintMask.from_npz(path, dict(ready, **{field: val}))

  def test_rlog_replay_proves_origin_and_requires_unique_timely_model(self):
    identity = {
      'recording': self.e.recording,
      'camera': 'road',
      'source_frame_id': 12,
      'source_eof_ns': self.e.eof_ns,
      'source_size': self.e.source_size,
      'model_sha256': '3' * 64,
      'output_name': 'paint',
      'rlog_set_sha256': 'a' * 64,
    }
    ready = dict(identity, status='ready', task='paint', backend='snpe-dsp', mask='paint-12.npz')
    self.ids[:] = PAINT_CLASSES.index('double_yellow')
    with TemporaryDirectory() as tmp:
      folder = Path(tmp)
      np.savez(
        folder / ready['mask'], **identity, labels=PAINT_CLASSES, label_ids=self.ids, confidence=self.confidence, roi=self.g.roi, content_roi=self.g.content_roi
      )
      events = [self.cam, self.m, self.cal, self.dev]

      def replay(rows, logs=events, digest='a' * 64):
        return list(replay_surfaces(rows, logs, folder, digest))

      (result,) = replay([ready])
      self.assertEqual([lane['supported_class'] for lane in result['lanes']], ['double_yellow'] * 4)
      self.assertEqual(replay([dict(ready, status='late_result')]), [])
      self.assertEqual(replay([ready], events + [self.m])[0]['reason'], 'missing_or_ambiguous_exposure')
      self.assertEqual(replay([ready], events[:2])[0]['reason'], 'missing_or_invalid_event')
      with self.assertRaises(ValueError):
        replay([ready], digest='b' * 64)
      with self.assertRaises(ValueError):
        replay([dict(ready, rlog_set_sha256='b' * 64)], digest='b' * 64)


if __name__ == '__main__':
  unittest.main()
