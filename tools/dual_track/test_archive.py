import hashlib
import json

import numpy as np
import pytest

from . import archive


def camera(path):
  import av
  with av.open(str(path), 'w') as movie:
    movie.metadata['title'] = 'private identifier'
    stream = movie.add_stream('libx264', rate=20)
    stream.width, stream.height = 160, 96
    for i in range(180):
      frame = av.VideoFrame.from_ndarray(np.full((96, 160, 3), i, np.uint8), format='rgb24')
      for packet in stream.encode(frame):
        movie.mux(packet)
    for packet in stream.encode():
      movie.mux(packet)


def test_event_uses_real_pts_keeps_clip_local_and_excludes_source_identifiers(tmp_path, monkeypatch):
  import av
  src = tmp_path / 'private.mp4'
  camera(src)
  calls = []
  def review(jpeg, consent):
    calls.append((jpeg.name, consent))
    return 'roadworks'
  monkeypatch.setattr(archive, 'review', review)
  for share in (False, True):
    folder = archive.archive(src, tmp_path / 'events', 4.01, 'unknown', consent=True, share=share)
    raw = (folder / 'event.json').read_bytes()
    info = json.loads(raw)
    assert b'private' not in raw and info['frame_s'] == 4 and info['start_s'] == 1.05 and info['end_s'] == 7
    assert info['reviewed'] is share and info['tag'] == 'unknown'
    assert info['sha256']['clip.mp4'] == hashlib.sha256((folder / 'clip.mp4').read_bytes()).hexdigest()
    with av.open(str(folder / 'clip.mp4')) as movie:
      assert 'title' not in movie.metadata and len(movie.streams) == 1
      decoded = list(movie.decode(video=0))
      assert len(decoded) == info['frames'] == 120 and decoded[0].time == 0
      assert decoded[-1].time == pytest.approx(5.95, abs=.0001)
  assert calls == [('frame.jpg', True)]


def test_no_consent_or_missing_frame_leaves_no_archive(tmp_path):
  root = tmp_path / 'events'
  src = tmp_path / 'private.mp4'
  with pytest.raises(PermissionError):
    archive.archive(src, root, 4, 'unknown', share=True)
  assert not root.exists()
  camera(src)
  for at in (100, -1, float('nan')):
    with pytest.raises(ValueError):
      archive.archive(src, root, at, 'unknown', consent=True)
    assert not list(root.iterdir())
