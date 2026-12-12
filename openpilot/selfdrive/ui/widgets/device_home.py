import time

import pyray as rl

from openpilot.selfdrive.ui.home_surface import home_scene, home_status
from openpilot.selfdrive.ui.widgets.garage import landscape
from openpilot.system.ui.lib.application import FontWeight, font_fallback, gui_app
from openpilot.system.ui.lib.formosa import mark
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.lib.text_measure import measure_text_cached


def draw_symbol(key, box, unit, color):
  x, y = box.x + box.width/2, box.y + unit*16

  def point(u, v):
    return rl.Vector2(x+u*unit, y+v*unit)

  def line(a, b, c, d):
    rl.draw_line_ex(point(a, b), point(c, d), unit*1.65, color)

  def frame(a, b, w, h):
    rl.draw_rectangle_lines_ex(rl.Rectangle(x+a*unit, y+b*unit, w*unit, h*unit), unit*1.6, color)

  if key == "settings":
    for offset, center in ((-5, -4), (0, 4), (5, -1)):
      line(-9, offset, 9, offset)
      rl.draw_circle_v(point(center, offset), 2.3*unit, color)
  elif key == "pair":
    for a, b in ((-8, -8), (1, -8), (-8, 1)):
      frame(a, b, 7, 7)
    line(2, 1, 2, 6)
    line(5, 7, 9, 7)
    line(7, 1, 7, 4)
  elif key == "web":
    frame(-10, -7, 20, 15)
    line(-9, -2, 9, -2)
    line(-6, 2, -2, 2)
  elif key == "remote":
    frame(-10, -8, 20, 13)
    line(0, 5, 0, 8)
    line(-5, 8, 5, 8)
  elif key == "more":
    for u in (-6, 0, 6):
      rl.draw_circle_v(point(u, 0), unit*2, color)
  else:
    line(-9, 7, -5, -7)
    line(9, 7, 5, -7)
    line(0, -7, 0, -2)
    line(0, 2, 0, 7)


class DeviceHome:
  def __init__(self, compact):
    self.compact = compact
    self.hits = {}
    self.pressed = None
    self._sample_key = self._sample = None

  @staticmethod
  def _sample_key_valid(sm, now):
    return 0 <= now - sm.logMonoTime.get("deviceState", 0) * 1e-9 < 2.5

  def render(self, rect, branch, address, experimental=False):
    from openpilot.selfdrive.ui.ui_state import ui_state
    sm = ui_state.sm
    now = time.monotonic()
    # No new subscribers, polling threads or disk reads. Invalidate a source
    # immediately on transition, even when the device message has not changed.
    key = (int(now), self._sample_key_valid(sm, now), sm.logMonoTime.get("deviceState"), sm.valid.get("deviceState"), ui_state.started,
           ui_state.model_transition.current, getattr(ui_state.CP, "carFingerprint", None))
    if self._sample_key != key:
      self._sample = home_status(ui_state, now, time.time())
      self._sample_key = key
    self.draw(rect, self._sample, branch, address, experimental)

  def draw(self, rect, status, branch, address, experimental=False):
    w, h, split, top, dock, actions = home_scene(self.compact)
    sx, sy = rect.width / w, rect.height / h
    unit = min(sx, sy)
    day = status.day
    ink, muted, accent, base, surface, active = (
      (0x102838, 0x465F70, 0x006E75, 0xEAF2F6, 0xFFFFFF, 0xC2E9ED) if day else
      (0xF1F8FF, 0xA2B9CA, 0x62E4DC, 0x081421, 0x14283B, 0x22485B))
    def color(rgb):
      return rl.get_color(rgb * 256 + 255)

    def box(x, y, width, height):
      return rl.Rectangle(rect.x + x*sx, rect.y + y*sy, width*sx, height*sy)

    def label(area, value, size, rgb, align=0, bold=False):
      font = font_fallback(gui_app.font(FontWeight.BOLD if bold else FontWeight.MEDIUM), value)
      size = max(1, int(size * unit))
      width = measure_text_cached(font, value, size).x
      if width > area.width:
        size = max(1, int(size * area.width / width))
        width = measure_text_cached(font, value, size).x
      pos = rl.Vector2(round(area.x+(area.width-width)*align), round(area.y+(area.height-size)*.5))
      rl.draw_text_ex(font, value, pos, size, 0, color(rgb))

    rl.draw_rectangle_rec(rect, color(base))
    self.hits = {key: box(*bounds) for key, bounds in actions.items()}
    mark(rect.x + sx*12, rect.y + sy*(top*.5-11), unit*22, color(accent), color(0xFFAE53))
    label(box(41, 0, 145, top), "FormosaPilot", 20, ink, bold=True)
    label(box(194, 0, 42, top), "C4" if self.compact else "C3X", 15, accent, bold=True)
    version = branch.split(" · ")[-1][:7] if " · " in branch else ""
    if version:
      label(box(244, 0, w-397, top), "#" + version, 13, muted)
    label(box(w-149, 0, 62, top), status.network, 14, muted, 1)
    label(box(w-80, 0, 68, top), status.clock, 20, ink, 1, True)

    art = self.hits["driving"]
    landscape(art, day, status.vehicle)
    name = f"Kia {status.vehicle}" if status.vehicle else "FormosaPilot"
    label(box(20, top+2, split-135, 28), name, 17, ink, bold=True)
    label(box(split-114, top+2, 91, 28), tr("Driving Personality"), 14, ink, 1)
    arrow = box(split-17, top+11, 5, 10)
    tip = rl.Vector2(arrow.x+arrow.width, arrow.y+arrow.height/2)
    for y in (arrow.y, arrow.y+arrow.height):
      rl.draw_line_ex(rl.Vector2(arrow.x, y), tip, unit*1.8, color(ink))
    if self.pressed == "driving":
      rl.draw_rectangle_lines_ex(art, 2*unit, color(accent))

    model = {"standby": tr("Standby"), "internal": tr("Local model"), "usbGpu": "eGPU", "jetlink": "JetLink"}
    info = (("CPU", status.cpu), ("GPU", status.gpu), (tr("Free storage"), status.space),
            (tr("Driving model"), model.get(status.model, "—")))
    x = split + 8
    width, height = w-x-10, dock-top-7
    rl.draw_rectangle_rounded(box(x, top, width, height), .12, 5, color(surface))
    for i, (title, value) in enumerate(info):
      y = top + i*height/4
      if i:
        rl.draw_rectangle_rec(box(x+11, y, width-22, .7), color(base))
      label(box(x+11, y, width*.50-11, height/4), title, 14, muted)
      label(box(x+width*.5, y, width*.5-11, height/4), value, 16, accent if i == 3 else ink, 1, True)

    titles = {"settings": tr("Device Settings"), "pair": "FormosaLink", "web": "Carrot Web",
              "remote": tr("Remote screen"), "more": tr("Device services"),
              "mode": tr("Hold") + " · " + (tr("Experimental mode") if experimental else tr("Standard mode"))}
    for key, title in titles.items():
      if key not in self.hits:
        continue
      area = self.hits[key]
      primary = key == "pair"
      fill = active if key == self.pressed else accent if primary else surface
      fg = base if primary and key != self.pressed else ink
      rl.draw_rectangle_rounded(area, .26, 5, color(fill))
      if key == "web" and address and address not in ("Offline", tr("Offline"), "—", "0.0.0.0"):
        label(rl.Rectangle(area.x+4*sx, area.y+4*sy, area.width-8*sx, 22*sy), address[:45], 13, accent, .5)
      else:
        draw_symbol(key, area, unit, color(fg if primary else accent))
      label(rl.Rectangle(area.x+4*sx, area.y+26*sy, area.width-8*sx, area.height-29*sy), title, 14, fg, .5, primary)

  def hit(self, pos):
    return next((key for key, rect in self.hits.items() if rl.check_collision_point_rec(pos, rect)), None)
