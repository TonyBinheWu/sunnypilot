from types import SimpleNamespace as NS

import pytest

pytest.importorskip('pyray')

from openpilot.selfdrive.ui.onroad import scene_hud  # noqa: E402


@pytest.mark.parametrize('own,mapped,text,ring', [(80, 100, '80', scene_hud.RED), (None, 100, '100', 0x8C9AA6), (None, None, None, None)])
def test_the_limit_of_the_map_is_grey_and_only_without_another(monkeypatch, own, mapped, text, ring):
  drawn, rings = [], []
  for name in ('shade', 'text'):
    monkeypatch.setattr(scene_hud, name, lambda *args, **kwargs: drawn.append(args[0]) or 0.)
  fake = {name: lambda *args, **kwargs: None for name in ('draw_rectangle_rounded', 'draw_rectangle_rec')}
  monkeypatch.setattr(scene_hud, 'rl', NS(**fake, Vector2=lambda x, y: NS(x=x, y=y), Rectangle=lambda *a: a, draw_circle_v=lambda _c, _r, c: rings.append(c)))
  monkeypatch.setattr(scene_hud, 'color', lambda rgb, *_: rgb)
  monkeypatch.setattr(scene_hud.SceneHud, '_confidence', lambda *_: (_ for _ in ()).throw(StopIteration))
  data = {'speedKph': 50., 'cruiseKph': 80., 'limitKph': own, 'mapLimitKph': mapped}
  with pytest.raises(StopIteration):
    scene_hud.SceneHud(True).draw(NS(x=0, y=0, width=536, height=240), NS(sm=None, is_metric=True), data)
  assert rings[:1] == ([] if ring is None else [ring])
  assert text is None and len(rings) == 0 or text in drawn
