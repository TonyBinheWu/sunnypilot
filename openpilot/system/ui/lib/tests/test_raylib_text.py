"""Exercise text rendering without a graphics context or the removed raygui API."""
import ast
import math
import re
from collections import OrderedDict
from collections.abc import Callable
from enum import IntEnum
from itertools import zip_longest
from pathlib import Path
from types import SimpleNamespace
from typing import Union

import pytest


UI_DIR = Path(__file__).resolve().parents[2]


def load_definitions(path, namespace, names=None):
  tree = ast.parse(path.read_text(encoding="utf-8"))
  tree.body = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))
               and (names is None or node.name in names)]
  exec(compile(tree, str(path), "exec"), namespace)


@pytest.fixture
def renderer():
  def vector(x=0, y=0):
    return SimpleNamespace(x=x, y=y)

  def rectangle(x=0, y=0, width=0, height=0):
    return SimpleNamespace(x=x, y=y, width=width, height=height)

  class Widget:
    def __init__(self):
      self._rect = rectangle()

    def render(self, rect):
      self._rect = rect
      self._render(rect)

  # Deliberately omit all Gui* enums and gui_* functions, as in comma-deps-raylib.
  draw_calls = []
  def draw_text(font, text, position, *args):
    draw_calls.append((font, text, vector(position.x, position.y), *args))
  rl = SimpleNamespace(Vector2=vector, Rectangle=rectangle, Texture=object, Color=object, Font=object,
                       draw_calls=draw_calls, draw_text_ex=draw_text,
                       begin_scissor_mode=lambda *args: None, end_scissor_mode=lambda: None)
  font = SimpleNamespace(texture=SimpleNamespace(id=1))
  namespace = {
    "IntEnum": IntEnum, "math": math, "Callable": Callable, "Union": Union, "zip_longest": zip_longest,
    "rl": rl, "Widget": Widget, "FontWeight": SimpleNamespace(NORMAL=0),
    "DEFAULT_TEXT_SIZE": 20, "DEFAULT_TEXT_COLOR": object(), "FONT_SCALE": 1, "ICON_PADDING": 15,
    "gui_app": SimpleNamespace(font=lambda weight: font), "font_fallback": lambda font, text=None: font,
    "measure_text_cached": lambda font, text, size, spacing=0: vector(len(text) * 10, size),
    "find_emoji": lambda text: [], "_cache": OrderedDict(), "_MAX_ENTRIES": 1024,
  }
  load_definitions(UI_DIR / "lib/application.py", namespace, {"TextAlignment", "TextAlignmentVertical"})
  load_definitions(UI_DIR / "lib/wrap_text.py", namespace)
  # Evaluate defaults on the real label classes/functions to catch import-time API failures.
  load_definitions(UI_DIR / "widgets/label.py", namespace)
  return SimpleNamespace(**namespace, namespace=namespace)


@pytest.mark.parametrize("horizontal,x", [(0, 10), (1, 50), (2, 90)])
@pytest.mark.parametrize("vertical,y", [(0, 20), (1, 60), (2, 100)])
def test_label_alignment_without_raygui(renderer, horizontal, x, vertical, y):
  renderer.gui_label(renderer.rl.Rectangle(10, 20, 100, 100), "ab", font_size=20,
                     alignment=horizontal, alignment_vertical=vertical)
  position = renderer.rl.draw_calls[-1][2]
  assert (position.x, position.y) == (x, y)


def test_text_box_wraps_and_preserves_line_spacing(renderer):
  renderer.gui_text_box(renderer.rl.Rectangle(10, 20, 50, 100), "one two three", font_size=20, line_scale=1.5)
  calls = renderer.rl.draw_calls
  assert [call[1] for call in calls] == ["one", "two", "three"]
  assert [(call[2].x, call[2].y) for call in calls] == [(10, 20), (10, 50), (10, 80)]


def test_text_box_bottom_right_alignment_and_color(renderer):
  color = object()
  renderer.gui_text_box(renderer.rl.Rectangle(10, 20, 100, 100), "ab\nc", font_size=20,
                        color=color, alignment=2, alignment_vertical=2)
  calls = renderer.rl.draw_calls
  assert [(call[2].x, call[2].y) for call in calls] == [(90, 80), (100, 100)]
  assert all(call[5] is color for call in calls)


def test_text_box_empty_text(renderer):
  renderer.gui_text_box(renderer.rl.Rectangle(0, 0, 100, 100), "")
  assert not renderer.rl.draw_calls


def test_ui_does_not_reference_removed_raygui_api():
  for root in (UI_DIR, UI_DIR.parents[1] / "selfdrive/ui"):
    for path in root.rglob("*.py"):
      tree = ast.parse(path.read_text(encoding="utf-8"))
      for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "rl":
          assert not node.attr.startswith(("Gui", "gui_")), f"{path}:{node.lineno}: {node.attr}"


@pytest.fixture
def korean_renderer(renderer):
  """Run real fallback, measurement, wrapping and labels with distinct font widths."""
  scope = renderer.namespace
  weights = scope["FontWeight"]
  weights.DISPLAY, weights.UNIFONT = 1, 2
  normal = SimpleNamespace(texture=SimpleNamespace(id=1), advance=10, baseSize=20, glyphCount=95, glyphPadding=0)
  display = SimpleNamespace(texture=SimpleNamespace(id=2), advance=20, baseSize=20, glyphCount=12000, glyphPadding=0)
  app = scope["gui_app"]
  app.font = lambda weight: display if weight == weights.DISPLAY else normal
  app.has_font = lambda weight: True
  language = SimpleNamespace(value="en")
  scope.update(re=re, multilang=SimpleNamespace(requires_unifont=lambda: language.value == "ko"))
  tree = ast.parse((UI_DIR / "lib/application.py").read_text(encoding="utf-8"))
  patterns = [n for n in tree.body if isinstance(n, ast.Assign) and
              any(isinstance(t, ast.Name) and t.id in {"_KOREAN_TEXT_RE", "_CJK_TEXT_RE"} for t in n.targets)]
  exec(compile(ast.Module(body=patterns, type_ignores=[]), "application.py", "exec"), scope)
  load_definitions(UI_DIR / "lib/application.py", scope, {"font_fallback"})

  measurements = []
  def measure(font, text, size, spacing):
    measurements.append((font, text))
    return scope["rl"].Vector2(len(text) * font.advance, size)
  scope["rl"].measure_text_ex = measure
  measure_scope = {**scope, "OrderedDict": OrderedDict, "_cache": OrderedDict(), "_MAX_ENTRIES": 2048, "_MAX_TEXT_LENGTH": 512}
  load_definitions(UI_DIR / "lib/text_measure.py", measure_scope)
  scope["measure_text_cached"] = measure_scope["measure_text_cached"]
  return SimpleNamespace(**scope, namespace=scope, normal=normal, display=display, language=language, measurements=measurements)


@pytest.mark.parametrize("text", ["한글", "AB 한글", "ㄱㅏ", "가", "힣", "한글".encode(), b"\xff" + "한글".encode()])
def test_english_locale_selects_korean_font(korean_renderer, text):
  r = korean_renderer
  assert r.font_fallback(r.normal, text) is r.display


@pytest.mark.parametrize("text", ["繁體中文", "駕駛控制方式", "CAN 錯誤：請檢查連線！", "（設定）", "車輛".encode(), "日本語",
                                  "沒有警示", "外接 GPU", "遠端 Carrot 網頁", "掃描 QR 配對"])
def test_mixed_locale_cjk_uses_multilingual_font_for_measurement_and_draw(korean_renderer, text):
  r = korean_renderer
  assert r.font_fallback(r.normal, text) is r.display
  value = text.decode() if isinstance(text, bytes) else text
  label = r.Label(value, font_size=20)
  label.render(r.rl.Rectangle(0, 0, 800, 120))
  assert r.rl.draw_calls
  assert all(call[0] is r.display for call in r.rl.draw_calls)
  assert all(font is r.display for font, _ in r.measurements)


@pytest.mark.parametrize("text", [None, "", "speed 100", "35° / € £ ¥", "français – ñü", "⚠️ 🛑", b"speed", b"\xff"])
def test_latin_symbols_and_emoji_keep_requested_font(korean_renderer, text):
  r = korean_renderer
  assert r.font_fallback(r.normal, text) is r.normal


def test_legacy_locale_and_bootstrap_without_display_font(korean_renderer):
  r = korean_renderer
  assert r.font_fallback(r.normal) is r.normal
  r.language.value = "ko"
  assert r.font_fallback(r.normal) is r.display
  r.gui_app.has_font = lambda weight: False
  assert r.font_fallback(r.normal, "한글") is r.normal


@pytest.mark.parametrize("label_class", ["Label", "UnifiedLabel"])
def test_mixed_label_wraps_and_draws_with_one_font_then_restores_ascii(korean_renderer, label_class):
  r = korean_renderer
  label = getattr(r, label_class)("한글 AB CD", font_size=20)
  label.render(r.rl.Rectangle(0, 0, 105, 120))
  calls = r.rl.draw_calls
  assert [c[1] for c in calls] == ["한글 AB", "CD"]
  assert all(c[0] is r.display for c in calls)
  assert all(f is r.display for f, _ in r.measurements)
  calls.clear()
  label.set_text("AB CD")
  label.render(r.rl.Rectangle(0, 0, 105, 120))
  assert [c[1] for c in calls] == ["AB CD"]
  assert all(c[0] is r.normal for c in calls)


@pytest.mark.parametrize("label_class", ["gui_label", "Label", "UnifiedLabel"])
def test_eliding_away_korean_keeps_measurement_and_draw_font(korean_renderer, label_class):
  r = korean_renderer
  rect = r.rl.Rectangle(0, 0, 105, 40)
  if label_class == "gui_label":
    r.gui_label(rect, "ABCDEFG한글", font_size=20)
  else:
    kwargs = {"elide_right": True} if label_class == "Label" else {"elide": True, "wrap_text": False}
    label = getattr(r, label_class)("ABCDEFG한글", font_size=20, **kwargs)
    label.render(rect)
  call = r.rl.draw_calls[-1]
  assert call[1].isascii() and call[1].endswith("...")
  assert call[0] is r.display
  assert len(call[1]) * r.display.advance <= rect.width


def test_locale_change_invalidates_label_and_measurement_caches(korean_renderer):
  r = korean_renderer
  label = r.UnifiedLabel("AB", font_size=20)
  rect = r.rl.Rectangle(0, 0, 100, 40)
  for language, font, width in [("en", r.normal, 20), ("ko", r.display, 40), ("en", r.normal, 20)]:
    r.language.value = language
    label.render(rect)
    assert label.text_width == width
    assert r.rl.draw_calls[-1][0] is font


@pytest.mark.parametrize("label_class", ["Label", "UnifiedLabel"])
def test_emoji_splits_keep_korean_label_font_and_advance(korean_renderer, label_class):
  r = korean_renderer
  def find_emoji(text):
    index = text.find("🙂")
    return [(index, index + 1, "🙂")] if index >= 0 else []
  r.namespace["find_emoji"] = find_emoji
  textures = iter([SimpleNamespace(id=0, height=0), SimpleNamespace(id=0, height=20), SimpleNamespace(id=1, height=20)])
  r.namespace["emoji_tex"] = lambda emoji: next(textures)
  r.measure_text_cached.__globals__["find_emoji"] = find_emoji
  drawn = []
  r.rl.draw_texture_ex = lambda tex, *args: drawn.append(tex.id)
  label = getattr(r, label_class)("AB🙂한글", font_size=20)
  for expected_draws in ([], [], [1]):
    r.rl.draw_calls.clear()
    label.render(r.rl.Rectangle(0, 0, 300, 40))
    assert drawn == expected_draws
    calls = r.rl.draw_calls
    assert [c[1] for c in calls] == ["AB", "한글"]
    assert all(c[0] is r.display for c in calls)
    # A missing texture still reserves the measured emoji width for the next frame.
    assert calls[1][2].x - calls[0][2].x == 60


def test_emoji_cache_owns_only_valid_textures_and_flushes_before_release(monkeypatch):
  import importlib.util
  import sys
  from contextlib import nullcontext
  from unittest.mock import Mock

  calls = []
  texture_ids = iter([0, 1, 2, 3, 4])
  def upload(image):
    assert (image.width, image.height, image.mipmaps, image.format) == (128, 128, 1, 7)
    assert len(image.data) == 128 * 128 * 4
    return SimpleNamespace(id=next(texture_ids))

  rl = SimpleNamespace(Texture=object, Image=SimpleNamespace, ffi=SimpleNamespace(from_buffer=memoryview, cast=lambda _, buf: buf),
                       PixelFormat=SimpleNamespace(PIXELFORMAT_UNCOMPRESSED_R8G8B8A8=7),
                       load_texture_from_image=upload, rl_draw_render_batch_active=lambda: calls.append("flush"),
                       unload_texture=lambda texture: calls.append(texture.id))
  image = Mock()
  image.tobytes.return_value = bytes(128 * 128 * 4)
  pil = SimpleNamespace(Image=Mock(), ImageDraw=Mock(), ImageFont=Mock())
  pil.Image.new.side_effect = lambda *args: nullcontext(image)
  monkeypatch.setitem(sys.modules, "pyray", rl)
  monkeypatch.setitem(sys.modules, "PIL", pil)
  monkeypatch.setitem(sys.modules, "openpilot.system.ui.lib.application", SimpleNamespace(FONT_DIR=UI_DIR))
  spec = importlib.util.spec_from_file_location("emoji_cache_test", UI_DIR / "lib/emoji.py")
  emoji = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(emoji)
  emoji._CACHE_LIMIT = 2

  assert emoji.emoji_tex("🚘").id == 0
  assert not emoji._cache
  first = emoji.emoji_tex("🚘")
  assert emoji.emoji_tex("🚦").id == 2
  assert emoji.emoji_tex("🚘") is first
  assert emoji.emoji_tex("🔋").id == 3
  assert list(emoji._cache) == ["🚘", "🔋"]
  assert calls == ["flush", 2]
  emoji.clear_emoji_cache()
  emoji.clear_emoji_cache()
  assert calls == ["flush", 2, "flush", 1, 3]
  assert not emoji._cache
  pil.ImageFont.truetype.assert_called_once()
  assert emoji.emoji_tex("🚘").id == 4
  assert pil.ImageFont.truetype.call_count == 2
  emoji.clear_emoji_cache()
  assert calls[-2:] == ["flush", 4]


def test_generated_and_source_fonts_cover_jamo_and_common_symbols(korean_renderer):
  r = korean_renderer
  font_dir = UI_DIR.parents[1] / "selfdrive/assets/fonts"
  tree = ast.parse((font_dir / "process.py").read_text(encoding="utf-8"))
  extra = [n for n in tree.body if isinstance(n, ast.Assign) and
           any(isinstance(t, ast.Name) and t.id in {"EXTRA_CHARS", "EXTRA_CJK_CHARS"} for t in n.targets)]
  scope = {"_languages": dict, "NATIVE_UI_DIR": font_dir.parents[2] / "sunnypilot/formosalink"}
  exec(compile(ast.Module(body=extra, type_ignores=[]), "process.py", "exec"), scope)
  load_definitions(font_dir / "process.py", scope, {"_char_sets"})
  base, generated = map(set, scope["_char_sets"]())

  tree = ast.parse((UI_DIR / "lib/application.py").read_text(encoding="utf-8"))
  app = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "GuiApplication")
  method = next(n for n in app.body if isinstance(n, ast.FunctionDef) and n.name == "_font_codepoints")
  scope.update(FontWeight=r.FontWeight, FONT_DIR=font_dir)
  exec(compile(ast.Module(body=[method], type_ignores=[]), "application.py", "exec"), scope)
  source = scope["_font_codepoints"]
  jamo = set(range(0x1100, 0x1200)) | set(range(0x3130, 0x3190))
  common = set(map(ord, scope["EXTRA_CHARS"]))
  assert jamo <= generated
  assert not jamo & base
  for weight in (r.FontWeight.DISPLAY, r.FontWeight.UNIFONT):
    assert jamo | common <= set(source(None, weight))
  assert common <= set(source(None, r.FontWeight.NORMAL))
  assert not jamo & set(source(None, r.FontWeight.NORMAL))


def test_source_fallback_keeps_all_traditional_translation_characters(korean_renderer):
  r = korean_renderer
  font_dir = UI_DIR.parents[1] / "selfdrive/assets/fonts"
  tree = ast.parse((UI_DIR / "lib/application.py").read_text(encoding="utf-8"))
  app = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "GuiApplication")
  method = next(n for n in app.body if isinstance(n, ast.FunctionDef) and n.name == "_font_codepoints")
  scope = {"FontWeight": r.FontWeight, "FONT_DIR": font_dir}
  exec(compile(ast.Module(body=[method], type_ignores=[]), "application.py", "exec"), scope)
  translated = (font_dir.parents[1] / "ui/translations/app_zh-CHT.po").read_text(encoding="utf-8")
  needed = {ord(c) for c in translated if ord(c) >= 128}
  needed.update(map(ord, "『繁體中文：設定、駕駛與雷達。』"))
  for weight in (r.FontWeight.DISPLAY, r.FontWeight.UNIFONT):
    assert needed <= set(scope["_font_codepoints"](None, weight))


def test_scrolling_label_reuses_geometry_but_updates_position_and_content(renderer):
  r = renderer
  measured = []
  original = r.namespace["measure_text_cached"]
  r.namespace["measure_text_cached"] = lambda *args: (measured.append(args), original(*args))[1]
  value = ["繁體中文設定說明"]
  label = r.Label(lambda: value[0], font_size=20)
  label.render(r.rl.Rectangle(10, 0, 300, 100))
  count = len(measured)
  for y in range(1, 121):
    label.render(r.rl.Rectangle(10, y, 300, 100))
  assert len(measured) == count
  assert r.rl.draw_calls[-1][2].y == 160
  value[0] = "已變更內容"
  label.render(r.rl.Rectangle(10, 120, 300, 100))
  assert len(measured) > count
  assert r.rl.draw_calls[-1][1] == value[0]
  count = len(measured)
  label.render(r.rl.Rectangle(10, 120, 30, 100))
  assert len(measured) > count
  count = len(measured)
  label.set_font_size(30)
  assert len(measured) > count


def test_wrap_cache_is_bounded_and_keeps_recent_entries(renderer):
  r = renderer
  font = r.gui_app.font(0)
  for i in range(1024):
    r.wrap_text(font, f"text {i}", 20, 200)
  recent = r.wrap_text(font, "text 0", 20, 200)
  r.wrap_text(font, "new entry", 20, 200)
  assert len(r.namespace["_cache"]) == 1024
  assert r.wrap_text(font, "text 0", 20, 200) is recent
  assert not any(key[4] == "text 1" for key in r.namespace["_cache"])


def test_gpu_font_releases_only_owned_bitmaps(monkeypatch):
  rl = pytest.importorskip('pyray')
  scope = {'rl': rl}
  load_definitions(UI_DIR / 'lib/application.py', scope, {'_release_glyph_pixels'})
  release = scope['_release_glyph_pixels']
  # A real Raylib allocation works on headless builders and uses the same
  # image destructor as a glyph cropped from a bitmap font atlas.
  glyphs = rl.ffi.cast('GlyphInfo *', rl.mem_alloc(rl.ffi.sizeof('GlyphInfo')))
  glyphs[0].value, glyphs[0].advanceX = ord('車'), 16
  glyphs[0].image = rl.gen_image_color(12, 16, rl.WHITE)
  font = rl.ffi.new('Font *', {'glyphs': glyphs, 'glyphCount': 1})[0]
  try:
    glyph = font.glyphs[0]
    assert glyph.image.data != rl.ffi.NULL
    with monkeypatch.context() as patch:
      patch.setattr(rl, 'get_font_default', lambda: font)
      release(font)
      assert glyph.image.data != rl.ffi.NULL
    release(font)
    release(font)
    assert glyph.image.data == rl.ffi.NULL
    assert (glyph.value, glyph.advanceX, glyph.image.width, glyph.image.height) == (ord('車'), 16, 12, 16)
  finally:
    rl.unload_font_data(glyphs, 1)


def test_language_atlas_loads_on_first_use_only_in_device_ui():
  from collections.abc import Iterable
  from enum import StrEnum

  tree = ast.parse((UI_DIR / 'lib/application.py').read_text(encoding='utf-8'))
  weights = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'FontWeight')
  app = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'GuiApplication')
  app.body = [n for n in app.body if isinstance(n, ast.FunctionDef) and n.name in {'_load_fonts', 'font', 'has_font'}]
  scope = {'BIG_UI': False, 'StrEnum': StrEnum, 'rl': SimpleNamespace(Font=object), 'Iterable': Iterable}
  exec(compile(ast.Module(body=[weights, app], type_ignores=[]), 'application.py', 'exec'), scope)
  weight = scope['FontWeight']
  for gpu_only, requested in ((True, (weight.DISPLAY, weight.UNIFONT)), (False, (weight.UNIFONT,)),
                              (True, (weight.NORMAL,))):
    ui = scope['GuiApplication']()
    ui._fonts = {}
    loaded = []

    def load(w, *, gpu_only):
      loaded.append((w, gpu_only))
      return object()

    ui._load_font = load
    ui._load_fonts(requested, gpu_only_fonts=gpu_only)
    assert ui.has_font(weight.NORMAL)
    assert ui.has_font(weight.UNIFONT) == (weight.UNIFONT in requested)
    assert ((weight.UNIFONT, gpu_only) in loaded) == (weight.UNIFONT in requested and not gpu_only)
    if weight.UNIFONT in requested:
      assert ui.font(weight.UNIFONT) is ui.font(weight.UNIFONT)
      assert loaded.count((weight.UNIFONT, gpu_only)) == 1
    else:
      with pytest.raises(KeyError):
        ui.font(weight.UNIFONT)
