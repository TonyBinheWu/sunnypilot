import pytest

from openpilot.selfdrive.ui.onroad import scene_guard as g


@pytest.fixture
def guard(monkeypatch):
  clock = [100.]
  monkeypatch.setattr(g, 'time', type('T', (), {'monotonic': staticmethod(lambda: clock[0])}))
  monkeypatch.setattr(g.rl, 'rl_set_texture', lambda _: None)
  monkeypatch.setattr(g.rl, 'rl_enable_backface_culling', lambda: None)
  result = g.SceneGuard(strict=False)
  result.clock = clock
  return result


def broken():
  raise ValueError('test')


def test_errors_do_not_leave_the_scene_and_the_camera_takes_over(guard):
  for _ in range(g.LIMIT - 1):
    assert guard.call(broken) is None and guard.call(lambda: 7) == 7  # the instruments go on
  assert not guard.tripped()
  guard.call(broken)
  assert guard.tripped()
  guard.clock[0] += g.PAUSE
  assert not guard.tripped()


def test_one_good_picture_clears_the_count(guard):
  def sometimes(fail):
    if fail:
      raise ValueError('test')

  for _ in range(3 * g.LIMIT):
    guard.call(sometimes, True)
    guard.call(sometimes, False)
  assert not guard.tripped()


def test_errors_stay_visible_in_tests():
  with pytest.raises(ValueError):
    g.SceneGuard(strict=True).call(broken)
