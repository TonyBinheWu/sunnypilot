from dataclasses import replace

import numpy as np
import pytest

from tools.signal_analysis.replay_box_edges import follow, video_frames
from tools.signal_analysis.replay_stop_boundary import RedSample, audit


def approach(distance=1.):
  return [RedSample(i, i*.1, max(0, 2-i)*.5, 'edge', 'box_near', distance+.025*max(0, 2-i)**2,
                    .1, i >= 2, True, True) for i in range(9)]


@pytest.mark.parametrize(('distance', 'verdict'), [(1., 'clear'), (.1, 'unknown'), (0., 'unknown'),
                                                   (-.1, 'touch_or_cross'), (-1., 'touch_or_cross')])
def test_front_bumper_interval(distance, verdict):
  result = audit(approach(distance))
  assert result['verdict'] == verdict
  assert result['min_clearance_bounds_m'] == pytest.approx([distance-.1, distance+.1])


@pytest.mark.parametrize('change', [
  {'line_kind': 'box_far'}, {'line_kind': 'crosswalk'}, {'line_kind': 'car_stop'}, {'line_id': 'other'},
  {'frame': 2}, {'eof': .2}, {'eof': .36}, {'line_m': 6.}, {'line_m': None}, {'line_m': float('nan')},
  {'speed': -1}, {'speed': True}, {'uncertainty_m': .51}, {'uncertainty_m': -1.}, {'verified_red': 1},
  {'uninterrupted': False}, {'stopped': False}, {'speed': .2},
])
def test_reject_bad_evidence(change):
  rows = approach()
  rows[3] = replace(rows[3], **change)
  assert audit(rows)['verdict'] == 'unknown'


def test_one_approach_including_creep():
  rows = approach(.3)
  for subset in ([], rows[:-1], rows[2:]):
    assert audit(subset)['verdict'] == 'unknown'
  assert audit([replace(r, line_kind='car_stop') for r in rows])['verdict'] == 'clear'
  # A second, closer stop must be included even after the initial hold.
  for i in range(9, 20):
    rows.append(replace(rows[8], frame=i, eof=.1*i, speed=float(i < 13), stopped=i >= 13,
                        line_m=.3-min(.4, .05+.1*(i-9))))
  assert audit(rows)['verdict'] == 'touch_or_cross'
  assert audit([replace(r, line_m=r.line_m+.08*r.frame) for r in approach()])['reason'] == 'range_drift'


def scene(far=185, near=220):
  image = np.full((300, 400, 3), 30, np.uint8)
  for y in (far, near):
    if y is not None:
      image[y, :] = 160
  return image


def track(frames, near=220):
  return list(follow(frames, far_y=185, near_y=near, left=100, right=300))


def test_reviewed_pair_no_substitution_after_occlusion():
  images = [scene(), scene(186, 222), scene(187, None), scene(188, 224)]
  rows = track((i, i*.05, image) for i, image in enumerate(images))
  assert [r['near_y'] for r in rows] == [220, 222, None, None]
  assert [r['far_y'] for r in rows] == [185, 186, None, None]


@pytest.mark.parametrize(('frame', 'eof'), [(1, 0.), (0, .05), (2, .05), (1, .2)])
def test_pair_loss_on_clock_failure(frame, eof):
  assert track([(0, 0., scene()), (frame, eof, scene())])[-1]['near_y'] is None


def test_partial_and_ambiguous_paint():
  partial = scene()
  partial[220, :220] = 30
  ambiguous = scene()
  ambiguous[224] = 160
  for image in (partial, ambiguous, scene(None, 220), scene(185, None)):
    assert track([(0, 0., image)])[0]['near_y'] is None
  with pytest.raises(ValueError):
    track([(0, 0., scene())], near=187)


def test_reject_incomplete_timeline(monkeypatch):
  import cv2

  class Reader:
    def read(self):
      return True, scene()

    def release(self):
      self.closed = True

  reader = Reader()
  monkeypatch.setattr(cv2, 'VideoCapture', lambda _: reader)
  with pytest.raises(ValueError, match='missing exposure'):
    list(video_frames('example', [dict(index=0, frame=1, eof=.1)], 0))
  assert reader.closed
