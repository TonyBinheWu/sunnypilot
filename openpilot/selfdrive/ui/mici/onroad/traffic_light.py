import time
import pyray as rl
from openpilot.selfdrive.ui.mici.onroad import SIDE_PANEL_WIDTH
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.widgets import Widget
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.selfdrive.ui.mici.onroad.confidence_ball import draw_circle_gradient
from openpilot.selfdrive.ui.signal_hold import LampMemory
from openpilot.selfdrive.ui.signal_status import signal_detection_paused, draw_signal_pause, signal_assist_status, draw_signal_assist, signal_display_visible


class TrafficLight(Widget):
  def __init__(self):
    super().__init__()
    self._radius = 24
    self._current_state = 0
    self._memory = LampMemory()

    # fade animation (0~1)
    self._alpha_filter = FirstOrderFilter(0.0, 1.0, 1/60.0)

  # --------------------------------------------------

  def is_visible(self):
    return self._alpha_filter.x > 0.05 or signal_display_visible(ui_state.sm)

  # --------------------------------------------------

  def _update_state(self):
    if signal_detection_paused(ui_state.sm):
      self._current_state = 3
      self._memory.reset()
      self._alpha_filter.x = 1.0
      return
    if self._current_state == 3:
      self._alpha_filter.x = 0.0
    # A single picture without the light does not switch the lamp off.
    lamp = self._memory.update(time.monotonic(), planner=int(ui_state.sm["longitudinalPlan"].trafficState),
                               moving=ui_state.sm["carState"].vEgo > .3)
    visible = lamp in ('red', 'green')
    if visible:
      self._current_state = 1 if lamp == 'red' else 2
    elif self._alpha_filter.x <= .01:
      self._current_state = 0

    # fade target
    self._alpha_filter.update(1.0 if visible else 0.0)

  # --------------------------------------------------

  def _render(self, _):
    alpha = max(0.0, min(1.0, self._alpha_filter.x))
    if alpha <= 0.01 and not signal_display_visible(ui_state.sm):
      return

    content_rect = rl.Rectangle(
      self.rect.x + self.rect.width - SIDE_PANEL_WIDTH,
      self.rect.y,
      SIDE_PANEL_WIDTH,
      self.rect.height,
    )

    center_x = content_rect.x + content_rect.width - self._radius
    center_y = self.rect.y + self._radius

    if self._current_state == 3:
      draw_signal_pause(center_x, center_y, self._radius)
      return

    # 
    if self._current_state == 1:
      top = rl.Color(255, 80, 80, int(255 * alpha))
      bottom = rl.Color(255, 0, 0, int(255 * alpha))
    else:
      top = rl.Color(120, 255, 120, int(255 * alpha))
      bottom = rl.Color(0, 255, 0, int(255 * alpha))

    draw_circle_gradient(center_x, center_y, self._radius, top, bottom)
    draw_signal_assist(ui_state.sm, center_x, center_y, self._radius)
