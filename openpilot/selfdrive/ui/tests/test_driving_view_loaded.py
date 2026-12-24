from pathlib import Path
import re
from types import SimpleNamespace

from openpilot.selfdrive.ui import ui

UI = Path(ui.__file__).parent


def test_every_late_module_of_the_driving_view_is_loaded_at_the_start():
  for name in ui.DRIVING_VIEW:
    assert (UI / (name.replace('.', '/') + '.py')).is_file(), name
  # Whatever the scene itself imports on use has to be in the list too
  text = (UI / 'onroad/reality_scene.py').read_text(encoding='utf-8')
  late = {f'{package}.{name}' if package == 'onroad' else package
          for package, name in re.findall(r'^\s+from openpilot\.selfdrive\.ui\.([\w.]+) import (\w+)', text, re.M)}
  assert late <= set(ui.DRIVING_VIEW)


def test_a_broken_module_does_not_keep_the_screen_off(monkeypatch):
  loaded, reported = [], []

  def load(name):
    loaded.append(name)
    if name.endswith('scene_objects'):
      raise ImportError(name)

  monkeypatch.setattr(ui, 'importlib', SimpleNamespace(import_module=load))
  monkeypatch.setattr(ui, 'cloudlog', SimpleNamespace(exception=reported.append))
  ui.load_driving_view()
  assert len(loaded) == len(ui.DRIVING_VIEW) and len(reported) == 1
