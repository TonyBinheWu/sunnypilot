"""Instruments over the 3D scene of the C4 and the C3X: large speed at the lower left, one message at the top, small signs at the right.

All sizes are pixels of the 536 x 240 C4 screen, larger screens scale them. Display only.
"""
import time

import pyray as rl

from openpilot.selfdrive.ui.camera_sign import CameraSign
from openpilot.selfdrive.ui.scc_lead_monitor import ACCELERATING, LOST, MISMATCH
from openpilot.selfdrive.ui.signal_hold import LAMPS, LampMemory
from openpilot.system.ui.lib.application import FontWeight, font_fallback, gui_app
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.lib.text_measure import measure_text_cached

WHITE, PANEL, AMBER, RED, GREEN = 0xFFFFFF, 0x0B1117, 0xFFB54E, 0xFF4B45, 0x41D77B
BLUE, BROWN, DARK_INK = 0x15497F, 0x5A2A14, 0x1D1300
REAR_RANGE = 60.  # m of the map of the vehicles behind

# Short words beside an arrow
DIRECTIONS = {
  'Navigation: turn left': (tr_noop('Turn left'), 'left'), 'Navigation: turn right': (tr_noop('Turn right'), 'right'),
  'Navigation: keep left': (tr_noop('Keep left'), 'slight left'), 'Navigation: keep right': (tr_noop('Keep right'), 'slight right'),
  'Navigation: sharp left': (tr_noop('Sharp left'), 'left'), 'Navigation: sharp right': (tr_noop('Sharp right'), 'right'),
  'Navigation: continue straight': (tr_noop('Go straight'), 'straight'), 'Navigation: U-turn': (tr_noop('U-turn'), 'uturn'),
  'Navigation: take left exit': (tr_noop('Left exit'), 'slight left'), 'Navigation: take right exit': (tr_noop('Right exit'), 'slight right'),
  'Navigation: roundabout': (tr_noop('Roundabout'), 'round'), 'Navigation: approaching destination': (tr_noop('Destination'), 'end'),
}
WORDS = (tr_noop('Room on the left'), tr_noop('Room on the right'), tr_noop('Check, then signal left'), tr_noop('Check, then signal right'),
         tr_noop('Changes lanes by itself, the lever stops it'))
# The set speed already says these
QUIET = {'Cruise speed plan', 'Accelerating to cruise limit', 'Gradual cruise acceleration', 'Cruise acceleration limited',
         'Factory cruise control', 'Longitudinal assist inactive', 'Speed reason unavailable', 'Longitudinal planner limiting speed'}
NEUTRAL = {'Following traffic', 'Following a camera lead', 'Gap opening, resuming cruise', 'Model speed plan', 'Standstill hold',
           'Driver pedal input', 'Auto Hold active · Cruise off'}
URGENT = {MISMATCH, ACCELERATING, LOST, 'Vehicle cutting in', 'Forward collision warning', 'Close radar target'}
NAVIGATION_AHEAD = 1000.  # m


def color(rgb, alpha=255):
  return rl.Color(rgb >> 16 & 255, rgb >> 8 & 255, rgb & 255, int(alpha))


class Theme:
  def __init__(self, night):
    self.night = night
    self.ink, self.soft, self.mint, self.off, self.fade = (
      (0xFFFFFF, 0xA9B4BE, 0x5DE0B0, 0x3A4752, 0x0B1117) if night else (0x0E1A24, 0x46586A, 0x00735A, 0xA9B7C1, 0xF3F7F9))


NIGHT, DAY = Theme(True), Theme(False)


def theme(night):
  return NIGHT if night else DAY


def scale(rect):
  return min(rect.height / 240, rect.width / 268, 1. if rect.height < 500 else 2.9)


def text(value, x, y, size, rgb, *, align=0., weight=FontWeight.MEDIUM, maximum=None, alpha=255):
  """Returns the drawn width. align: 0 starts at x, 1 ends there."""
  font = font_fallback(gui_app.font(weight), value)
  size = int(size)
  width = measure_text_cached(font, value, size).x
  if maximum is not None and width > maximum:
    size = max(9, int(size * maximum / width))
    width = measure_text_cached(font, value, size).x
  rl.draw_text_ex(font, value, rl.Vector2(round(x - width * align), round(y)), size, 0, color(rgb, alpha))
  return width


def shade(rect, view, s):
  """Quiets the road under the numbers and at its lower end."""
  rl.draw_rectangle_gradient_h(int(rect.x), int(rect.y), int(170 * s), int(rect.height), color(view.fade, 245 if view.night else 215), color(view.fade, 0))
  height = int(56 * s)
  rl.draw_rectangle_gradient_v(int(rect.x), int(rect.y + rect.height) - height, int(rect.width), height, color(view.fade, 0), color(view.fade, 225))


def arrow(x, y, s, kind, rgb=WHITE):
  paint, width = color(rgb), max(2., 3.4 * s)

  def line(*points):
    for (a, b), (c, d) in zip(points, points[1:], strict=False):
      rl.draw_line_ex(rl.Vector2(x + a * s, y + b * s), rl.Vector2(x + c * s, y + d * s), width, paint)

  side = -1 if 'left' in kind else 1
  if kind in ('left', 'right'):
    line((-6 * side, 11), (-6 * side, -3), (9 * side, -3))
    line((3 * side, -9), (9 * side, -3), (3 * side, 3))
  elif kind.startswith('slight'):
    line((-4 * side, 11), (-4 * side, 2), (7 * side, -9))
    line((-1 * side, -9), (7 * side, -9), (7 * side, -1))
  elif kind == 'uturn':
    line((7, 11), (7, -8), (-5, -8), (-5, 7))
    line((-10, 2), (-5, 8), (0, 2))
  elif kind == 'round':
    rl.draw_ring(rl.Vector2(x, y), 6 * s, 9 * s, 0, 360, 24, paint)
  elif kind == 'end':
    rl.draw_circle_v(rl.Vector2(x, y), 8 * s, paint)
    rl.draw_circle_v(rl.Vector2(x, y), 3 * s, color(BLUE))
  else:
    line((0, 11), (0, -9))
    line((-6, -3), (0, -10), (6, -3))


def eye(x, y, s, rgb):
  paint = color(rgb)
  for k in (0., .6, 1.2):
    rl.draw_ellipse_lines(int(x), int(y), (11 - k) * s, (6.5 - k) * s, paint)
  rl.draw_circle_v(rl.Vector2(x, y), 3.2 * s, paint)


def distance_text(meters, metric):
  if metric:
    return f'{meters} m' if meters < 1000 else f'{meters / 1000:.1f} km'
  return f'{round(meters * 3.28084)} ft' if meters < 161 else f'{meters / 1609.344:.1f} mi'


def message(data, metric):
  """The one most important message: (title, detail, arrow, background, ink)."""
  if data['lane']:
    words = data.get('laneDetail')
    detail = '' if words is None else tr(words[0]).format(words[1]) if words[1] is not None else tr(words[0])
    return tr(data['lane']), detail, None, *((BLUE, WHITE) if data.get('laneAct') else (AMBER, DARK_INK))
  reason = data['reason']
  if reason in URGENT:
    return tr(reason), '', None, AMBER, DARK_INK
  slowing = bool(reason) and reason not in QUIET and reason not in NEUTRAL
  navigation = data['navigation']
  if navigation and (navigation[1] <= NAVIGATION_AHEAD and not slowing or navigation[1] <= 150):
    label, meters = navigation
    word, kind = DIRECTIONS.get(label, (label, 'straight'))
    return distance_text(meters, metric), tr(word), kind, BLUE, WHITE
  if slowing:
    return tr(reason), '', None, BROWN, WHITE
  if data.get('suggestion'):
    title, todo = data['suggestion']
    return tr(title), tr(todo), 'slight left' if 'left' in title else 'slight right', BLUE, WHITE
  if reason in NEUTRAL:
    return tr(reason), '', None, PANEL, WHITE
  if navigation:
    label, meters = navigation
    word, kind = DIRECTIONS.get(label, (label, 'straight'))
    return distance_text(meters, metric), tr(word), kind, BLUE, WHITE
  return None


def notice(center, y, s, value, maximum, wait=None):
  """wait: (s left, part of it) as a ring at the end."""
  title, detail, kind, background, ink = value
  bold, medium = font_fallback(gui_app.font(FontWeight.BOLD), title), font_fallback(gui_app.font(FontWeight.MEDIUM), detail or ' ')

  def widths(k):
    return (measure_text_cached(bold, title, int(24 * k)).x, measure_text_cached(medium, detail, int(18 * k)).x + 10 * k if detail else 0.,
            34 * k if kind else 0., 42 * k if wait else 0.)

  k = s
  total = sum(widths(k)) + 28 * k
  if total > maximum:
    k = max(.5 * s, k * maximum / total)
    total = sum(widths(k)) + 28 * k
  first, second, icon, _ = widths(k)
  x = center - total / 2
  rl.draw_rectangle_rounded(rl.Rectangle(x, y, total, 40 * s), .42, 10, color(background, 238))
  middle, left = y + 20 * s, x + 14 * k
  if kind:
    arrow(left + 11 * k, middle, k, kind, ink)
  text(title, left + icon, middle - 12 * k, 24 * k, ink, weight=FontWeight.BOLD)
  if detail:
    text(detail, left + icon + first + 10 * k, middle - 9 * k, 18 * k, 0xCFE2F5 if ink == WHITE else ink)
  if wait:
    middle_x = left + icon + first + second + 26 * k
    rl.draw_ring(rl.Vector2(middle_x, middle), 11 * k, 15 * k, 0, 360, 28, color(ink, 70))
    rl.draw_ring(rl.Vector2(middle_x, middle), 11 * k, 15 * k, -90, -90 + 360 * wait[1], 28, color(ink))
    text(str(max(1, round(wait[0]))), middle_x, middle - 8 * k, 16 * k, ink, align=.5, weight=FontWeight.BOLD)


def selector_area(rect, s):
  return rl.Rectangle(rect.x + 190 * s, rect.y + rect.height - 56 * s, 270 * s, 46 * s)


def rear_map(x, y, s, cars, view):
  """Vehicles behind that the chase view does not show: the nearest at the top, 60 m at the lower edge."""
  width, height = 58 * s, 58 * s
  rl.draw_rectangle_rounded(rl.Rectangle(x - 6 * s, y - 22 * s, width + 12 * s, height + 28 * s), .18, 8, color(PANEL, 235))
  text(tr('Rear'), x + width / 2, y - 19 * s, 14 * s, NIGHT.soft, align=.5)
  middle = x + width / 2
  for side in (-1, 1):
    rl.draw_line_ex(rl.Vector2(middle + side * 9 * s, y), rl.Vector2(middle + side * 9 * s, y + height), max(1., s), color(NIGHT.off))

  def car(cx, cy, rgb):
    rl.draw_rectangle_rounded(rl.Rectangle(cx - 4 * s, cy, 8 * s, 11 * s), .4, 5, color(rgb))

  car(middle, y, WHITE)
  for z, side in cars:
    car(middle + max(-24., min(24., side * 5.2)) * s, y + 13 * s + (height - 24 * s) * min(1., -z / REAR_RANGE), AMBER if z > -20 else 0x9FB2C0)


def signal(x, y, s, lamp, remain, sm):
  """Traffic light, only while there is something to show."""
  from openpilot.selfdrive.ui.signal_status import draw_signal_assist, draw_signal_pause, signal_display_visible
  if lamp is None and not signal_display_visible(sm):
    return False
  radius = 20 * s
  rl.draw_circle_v(rl.Vector2(x, y), radius, color(PANEL, 235))
  if lamp == 'paused':
    draw_signal_pause(x, y, 15 * s)
    return True
  if lamp in LAMPS:
    rl.draw_circle_v(rl.Vector2(x, y), 14 * s, color({'red': RED, 'yellow': AMBER, 'green': GREEN}[lamp]))
  elif lamp in ('left', 'right', 'uturn'):
    arrow(x, y, s, lamp, GREEN if lamp != 'uturn' else AMBER)
  if remain:
    text(str(remain), x, y - 9 * s, 18 * s, WHITE if lamp not in ('left', 'right', 'uturn') else GREEN, align=.5, weight=FontWeight.BOLD)
  draw_signal_assist(sm, x, y, radius)
  return True


class SignalState:
  """One steady lamp. Remote countdowns come first."""
  def __init__(self):
    self.memory = LampMemory()

  def update(self, state, paused, remote, now, seen=None, moving=True):
    if paused:
      self.memory.reset()
      return 'paused', None
    remote = remote if remote and remote.get('lamp') in ('red', 'green', 'left', 'right', 'uturn') else None
    if remote and remote['lamp'] in LAMPS:
      seen = remote['lamp']
    lamp = self.memory.update(now, seen=seen, planner=state, moving=moving)
    if remote:
      return remote['lamp'], remote.get('remain')
    return lamp if lamp in LAMPS else None, None


class SceneHud:
  def __init__(self, compact):
    self.compact = compact
    self.signals = SignalState()
    self.confidence = 0.
    self.sign = CameraSign()
    self.updated = None

  def _confidence(self, sm, engaged, now):
    value = 0.
    if engaged:
      predictions = sm['modelV2'].meta.disengagePredictions
      value = (1 - max(predictions.brakeDisengageProbs or [1])) * (1 - max(predictions.steerOverrideProbs or [1]))
    dt = 1. if self.updated is None else max(0., min(now - self.updated, 1.))
    self.updated = now
    self.confidence += (value - self.confidence) * min(1., dt / .5)
    return max(0., min(1., self.confidence))

  def draw(self, rect, state, data, *, pane=None, night=True, right_night=None, gear='—', gap='—', engaged=False, overriding=False,
           signal_state=0, seen=None, remote=None, rear=(), lead=None, alert=False, credit=False, picking=False, around=None):
    """rect: the whole screen, pane: its part with the road. data: driving_intent(). Returns whether a lane message is shown."""
    now, sm = time.monotonic(), state.sm
    pane = pane or rect
    s = scale(rect)
    left, right = theme(night), theme(night if right_night is None else right_night)
    x, bottom, edge = rect.x, rect.y + rect.height, rect.x + rect.width
    shade(pane, left, s)
    factor = 1 if state.is_metric else .621371

    def number(key):
      return '—' if data[key] is None else str(round(data[key] * factor))

    # Lower left: the speed is the largest thing on the screen
    width = text(number('speedKph'), x + 20 * s, bottom - 80 * s, 70 * s, left.ink, weight=FontWeight.BOLD)
    text('km/h' if state.is_metric else 'mph', x + 26 * s + width, bottom - 35 * s, 16 * s, left.soft)
    # Grey: neither the car nor the navigation tells one, it comes from the map
    own = data['limitKph'] is not None or data.get('mapLimitKph') is None
    limit, y = number('limitKph' if own else 'mapLimitKph'), bottom - 102 * s
    if limit != '—':
      center = rl.Vector2(x + 38 * s, y)
      rl.draw_circle_v(center, 18 * s, color(RED if own else 0x8C9AA6))
      rl.draw_circle_v(center, 14 * s, color(WHITE))
      text(limit, center.x, y - 9 * s, 18 * s, 0x10151A, align=.5, weight=FontWeight.BOLD, maximum=25 * s)
    if (sign := self.sign.read(now)) is not None:
      # Read from a sign by the camera: smaller, over the limit of the road
      center = rl.Vector2(x + 38 * s, y - 38 * s)
      rl.draw_circle_v(center, 15 * s, color(RED))
      rl.draw_circle_v(center, 12 * s, color(WHITE))
      text(str(sign), center.x, center.y - 7.5 * s, 15 * s, 0x10151A, align=.5, weight=FontWeight.BOLD, maximum=21 * s)
      text(tr('Sign'), x + 60 * s, center.y - 7 * s, 13 * s, left.soft)
    column = x + 68 * s
    text(tr('Set speed') if engaged else tr('Not engaged'), column, y - 17 * s, 14 * s, left.soft)
    text(number('cruiseKph') if engaged else '—', column, y - 3 * s, 24 * s, left.mint if engaged else left.soft, weight=FontWeight.BOLD)

    # Right edge: always at the same place
    text(gear, edge - 20 * s, bottom - 64 * s, 36 * s, right.ink, align=1., weight=FontWeight.BOLD)
    level = int(gap) if gap.isdigit() else 0
    for i in range(4):
      rl.draw_rectangle_rounded(rl.Rectangle(edge - 72 * s, bottom - (36 + i * 8) * s, 18 * s, 5 * s), .8, 4, color(right.mint if i < level else right.off))
    if lead is not None and not self.compact:
      text(f'{lead:.0f} m' if state.is_metric else f'{lead * 3.28084:.0f} ft', edge - 20 * s, bottom - 88 * s, 16 * s, right.soft, align=1.)
    confidence = self._confidence(sm, engaged, now)
    top, height = rect.y + rect.height * .25, rect.height * .5
    rl.draw_rectangle_rounded(rl.Rectangle(edge - 7 * s, top, 4 * s, height), 1, 4, color(right.off))
    if engaged and confidence > .02:
      shown = right.soft if overriding else right.mint if confidence > .5 else AMBER if confidence > .2 else RED
      rl.draw_rectangle_rounded(rl.Rectangle(edge - 7 * s, top + height * (1 - confidence), 4 * s, height * confidence), 1, 4, color(shown))
    from openpilot.selfdrive.ui.signal_status import signal_detection_paused
    lamp, remain = self.signals.update(signal_state, signal_detection_paused(sm), remote, now, seen,
                                        getattr(sm['carState'], 'vEgo', 0.) > .3)
    signal(edge - 36 * s, rect.y + (78 if self.compact else 95) * s, s, lamp, remain, sm)
    if rear and not picking:
      rear_map(pane.x + pane.width - (138 if pane.width == rect.width else 70) * s, bottom - 128 * s, s, rear, right)
    if credit and not picking:
      text('© OpenStreetMap', pane.x + pane.width - (80 if pane.width == rect.width else 4) * s, bottom - 14 * s, max(10, 6 * s), left.soft, align=1.)
    if around is not None and around['lane'] and not picking:
      from openpilot.selfdrive.ui.onroad.scene_surroundings import draw_lanes
      draw_lanes(pane.x + pane.width - (64 if pane.width == rect.width else 20) * s, rect.y + 16 * s, s, around['lane'], around['hold'],
                 (PANEL, 0x5A6771) if right is NIGHT else (0xFFFFFF, 0xCFD6DC))
    if not alert:
      value = message(data, state.is_metric)
      if value:
        split = pane.width < rect.width
        center = pane.x + pane.width / 2 + (20 * s if split else 0)
        notice(center, rect.y + 10 * s, s, value, pane.width - (56 if split else 232) * s, data.get('laneWait') if data['lane'] else None)
    return bool(data['lane'])


def blind_spots(rect, s, left, right):
  """The whole edge of the screen. left / right: colour or None."""
  width = 13 * s
  for paint, x in ((left, rect.x), (right, rect.x + rect.width - width)):
    if paint is not None:
      rl.draw_rectangle_rec(rl.Rectangle(x, rect.y, width, rect.height), paint)
