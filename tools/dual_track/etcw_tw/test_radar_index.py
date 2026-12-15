import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from ..full_view import events, pairs
from . import ev6_scans as scans, radar_index as idx

POINT = (12., -.5, 1., .2)


def test_duplicate_buses_require_same_time_and_bytes():
  one = SimpleNamespace(history=[(1, [POINT]), (2, [POINT]), (3, [POINT])], payloads={1: b'a', 2: b'b', 3: b'c'})
  other = SimpleNamespace(history=[(1, [POINT]), (2, [POINT]), (4, [POINT])], payloads={1: b'a', 2: b'B', 4: b'c'})
  assert scans.consensus([one, other]) == [(1, [POINT]), (2, None), (3, None), (4, None)]
  other.payloads[1] = b'x'
  with pytest.raises(ValueError, match='ambiguous'):
    scans.consensus([one, other])


def test_partial_or_repeated_address_clears_history(monkeypatch):
  rx = object.__new__(scans.Receiver)
  rx.group, rx.history, rx.payloads = scans.CORNER, [], {}
  rx.parser = SimpleNamespace(update=lambda _: set(scans.CORNER), can_valid=True)
  monkeypatch.setattr(scans, 'decode', lambda *_: [POINT])
  frames = [(a, bytes(32), 2) for a in scans.CORNER]
  for i, batch in enumerate((frames, frames, frames, frames[:-1], frames, frames, frames, [frames[0]]*5, frames)):
    rx.update(1_000_000_000+i*30_000_000, batch)
  assert [i for i, (_, pts) in enumerate(rx.history) if pts] == [2, 6]


def test_only_earlier_fresh_good_radar():
  a = scans.Archive()
  now = 1_000_000_000
  a.native = [(now-1, (True, False)), (now+80_000_000, (False, False))]
  a.qualify = lambda: {scans.FRONT: [(now, [POINT]), (now+80_000_000, [POINT])], scans.CORNER: [(now, [POINT])]}
  rows = [(i, i, None, 0, [], 0., i, now+i) for i in (-1, 0, 56_000_000, 71_000_000, 82_000_000)]
  assert [len(r[4]) for r in a.recover(rows)] == [0, 2, 1, 0, 0]


def test_navigation_provider_and_source_freshness():
  def event(k, **kw):
    return SimpleNamespace(which=lambda: k, valid=True, logMonoTime=now, **{k: SimpleNamespace(**kw)})
  now = 3_000_000_000
  records = [event('gpsLocation', hasFix=True, latitude=24., longitude=121.),
             event('liveCalibration', calStatus='calibrated', rpyCalib=[0]*3),
             event('navInstruction', speedLimit=19.),
             *(event(k, segmentId=0, frameId=8, timestampEof=now) for k in ('roadEncodeIdx', 'wideRoadEncodeIdx'))]
  for stamp, value in ((now-10, 15.), (now+1, 19.), (1, 19.)):
    assert pairs([*records, event('navInstructionCarrot', speedLimit=15., carrotSourceMonoTime=stamp)])[0][-1] == value


def test_review_selection_needs_continuous_camera_and_manual_labels(monkeypatch):
  rows = [(i, i, None, 0, [POINT], 0., i, i*50_000_000) for i in range(172)]
  assert idx.candidate(rows, ([], []), .875) is None
  monkeypatch.setattr(idx.scenes, 'target', lambda *_: 0.)
  assert idx.candidate(rows, None, .875) == {'first': 132, 'scored_with_radar': 40}
  assert idx.candidate(rows[:80]+rows[81:]+[rows[-1]], None, .875) is None


def test_incremental_index_ignores_incomplete_and_expires_removed(tmp_path, monkeypatch):
  root = tmp_path/'dataset'
  folder = root/('a'*64)
  folder.mkdir(parents=True)
  output = tmp_path/'index.json'
  calls = []

  def analyze(path, recover):
    calls.append(path)
    return {'counts': {'segments': 1}, 'candidate': None}

  monkeypatch.setattr(idx, 'analyze', analyze)
  assert idx.refresh(root, output)['segments'] == 0
  for name in ('complete.json', 'rlog.zst', 'fcamera.hevc', 'ecamera.hevc'):
    (folder/name).write_bytes(b'x')
  for _ in range(2):
    assert idx.refresh(root, output)['segments'] == 1
  assert calls == [folder]
  with pytest.raises(ValueError, match='separate'):
    idx.refresh(root, output, recover=True)
  (folder/'rlog.zst').write_bytes(b'changed')
  idx.refresh(root, output)
  assert len(calls) == 2
  (folder/'complete.json').unlink()
  assert idx.refresh(root, output)['segments'] == 0
  assert json.loads(output.read_text())['records'] == {}


@pytest.mark.skipif(not os.getenv('EV6_RADAR_AUDIT'), reason='needs private EV6 reference logs and generated opendbc')
@pytest.mark.parametrize('name', ['spas.zst', 'later.zst'])
def test_archive_matches_recorded_sweeps(name):
  path = Path(os.environ['EV6_RADAR_AUDIT'])/name
  counts = scans.compare(events(path))
  for source in ('frontRadar', 'corner180'):
    assert counts[source+'_identical'] == counts[source+'_compared'] > 400
  a = scans.Archive()
  for _ in a.read(events(path)):
    pass
  with pytest.raises(ValueError, match='replace native'):
    a.qualify()
