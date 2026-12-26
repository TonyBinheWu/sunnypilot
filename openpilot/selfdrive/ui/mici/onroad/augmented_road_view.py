from openpilot.system.ui.lib.multilang import tr
import time
from functools import cached_property
import numpy as np
import pyray as rl
from openpilot.cereal import messaging, car, log
from msgq.visionipc import VisionStreamType
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.selfdrive.ui.render_diagnostics import RenderDiagnostics
from openpilot.selfdrive.ui.device_design import DrivingViewSelector
from openpilot.selfdrive.ui.onroad import scene_hud
from openpilot.selfdrive.ui.onroad.scene_guard import GUARD
from openpilot.selfdrive.ui.onroad.real_view import RealView
from openpilot.selfdrive.ui.overlay_state import OverlayState
from openpilot.system.ui.lib import native_draw, native_geometry, native_text
from openpilot.selfdrive.ui.mici.onroad import SIDE_PANEL_WIDTH
from openpilot.selfdrive.ui.mici.onroad.alert_renderer import AlertRenderer
from openpilot.selfdrive.ui.onroad.driver_preview import DriverPreview
from openpilot.selfdrive.ui.mici.onroad.hud_renderer import HudRenderer
from openpilot.selfdrive.ui.alpamayo_caption import AlpamayoCaption
from openpilot.selfdrive.ui.mici.onroad.model_renderer import ModelRenderer
from openpilot.selfdrive.ui.mici.onroad.vision_renderer import VisionRenderer
from openpilot.selfdrive.ui.mici.onroad.confidence_ball import ConfidenceBall
from openpilot.selfdrive.ui.mici.onroad.cameraview import CameraView
from openpilot.system.ui.lib.application import FontWeight, gui_app, MousePos, MouseEvent, TextAlignment, TextAlignmentVertical
from openpilot.system.ui.widgets.label import UnifiedLabel
from openpilot.system.ui.widgets import Widget
from openpilot.common.filter_simple import BounceFilter, FirstOrderFilter
from openpilot.common.transformations.camera import DEVICE_CAMERAS, DeviceCameraConfig, view_frame_from_device_frame
from openpilot.common.transformations.orientation import rot_from_euler
from enum import IntEnum

from openpilot.selfdrive.ui.mici.onroad.traffic_light import TrafficLight
import math
from openpilot.common.params import Params

OpState = log.SelfdriveState.OpenpilotState
CALIBRATED = log.LiveCalibrationData.Status.calibrated
ROAD_CAM = VisionStreamType.VISION_STREAM_ROAD
WIDE_CAM = VisionStreamType.VISION_STREAM_WIDE_ROAD
DEFAULT_DEVICE_CAMERA = DEVICE_CAMERAS["tici", "ar0231"]


class BookmarkState(IntEnum):
  HIDDEN = 0
  DRAGGING = 1
  TRIGGERED = 2

WIDE_CAM_MAX_SPEED = 5.0  # m/s (10 mph)
ROAD_CAM_MIN_SPEED = 10  # m/s (25 mph)

CAM_Y_OFFSET = 20


class BookmarkIcon(Widget):
  PEEK_THRESHOLD = 50  # If icon peeks out this much, snap it fully visible
  FULL_VISIBLE_OFFSET = 200  # How far onscreen when fully visible
  HIDDEN_OFFSET = -50  # How far offscreen when hidden

  def __init__(self, bookmark_callback):
    super().__init__()
    self._bookmark_callback = bookmark_callback
    self._icon = gui_app.texture("icons_mici/onroad/bookmark.png", 180, 180)
    self._offset_filter = BounceFilter(0.0, 0.1, 1 / gui_app.target_fps)

    # State
    self._interacting = False
    self._state = BookmarkState.HIDDEN
    self._swipe_start_x = 0.0
    self._swipe_current_x = 0.0
    self._is_swiping = False
    self._is_swiping_left: bool = False
    self._triggered_time: float = 0.0

  def is_swiping_left(self) -> bool:
    """Check if currently swiping left (for scroller to disable)."""
    return self._is_swiping_left

  def interacting(self):
    interacting, self._interacting = self._interacting, False
    return interacting

  def _update_state(self):
    if self._state == BookmarkState.DRAGGING:
      # Allow pulling past activated position with rubber band effect
      swipe_offset = self._swipe_start_x - self._swipe_current_x
      swipe_offset = min(swipe_offset, self.FULL_VISIBLE_OFFSET + 50)
      self._offset_filter.update(swipe_offset)

    elif self._state == BookmarkState.TRIGGERED:
      # Continue animating to fully visible
      self._offset_filter.update(self.FULL_VISIBLE_OFFSET)
      # Stay in TRIGGERED state for 1 second
      if rl.get_time() - self._triggered_time >= 1.5:
        self._state = BookmarkState.HIDDEN

    elif self._state == BookmarkState.HIDDEN:
      self._offset_filter.update(self.HIDDEN_OFFSET)

      if self._offset_filter.x < 1e-3:
        self._interacting = False

  def _handle_mouse_event(self, mouse_event: MouseEvent):
    return
    if not ui_state.started:
      return

    if mouse_event.left_pressed:
      # Store relative position within widget
      self._swipe_start_x = mouse_event.pos.x
      self._swipe_current_x = mouse_event.pos.x
      self._is_swiping = True
      self._is_swiping_left = False
      self._state = BookmarkState.DRAGGING

    elif mouse_event.left_down and self._is_swiping:
      self._swipe_current_x = mouse_event.pos.x
      swipe_offset = self._swipe_start_x - self._swipe_current_x
      self._is_swiping_left = swipe_offset > 0
      if self._is_swiping_left:
        self._interacting = True

    elif mouse_event.left_released:
      if self._is_swiping:
        swipe_distance = self._swipe_start_x - self._swipe_current_x

        # If peeking past threshold, transition to animating to fully visible and bookmark
        if swipe_distance > self.PEEK_THRESHOLD:
          self._state = BookmarkState.TRIGGERED
          self._triggered_time = rl.get_time()
          self._bookmark_callback()
        else:
          # Otherwise, transition back to hidden
          self._state = BookmarkState.HIDDEN

        # Reset swipe state
        self._is_swiping = False
        self._is_swiping_left = False

  def _render(self, _):
    """Render the bookmark icon."""
    if self._offset_filter.x > 0:
      icon_x = self.rect.x + self.rect.width - round(self._offset_filter.x)
      icon_y = self.rect.y + (self.rect.height - self._icon.height) / 2  # Vertically centered
      rl.draw_texture_ex(self._icon, rl.Vector2(icon_x, icon_y), 0.0, 1.0, rl.WHITE)


class AugmentedRoadView(CameraView):
  def __init__(self, bookmark_callback=None, stream_type: VisionStreamType = VisionStreamType.VISION_STREAM_ROAD):
    super().__init__("camerad", stream_type)
    self._bookmark_callback = bookmark_callback
    self._set_placeholder_color(rl.BLACK)

    self.params = Params()
    self._last_device_position = ""
    self._render_diagnostics = RenderDiagnostics('uiC4')

    self.device_camera: DeviceCameraConfig | None = None
    self.view_from_calib = view_frame_from_device_frame.copy()
    self.view_from_wide_calib = view_frame_from_device_frame.copy()

    self._last_calib_time: float = 0
    self._last_rect_dims = (0.0, 0.0)
    self._last_stream_type = stream_type
    self._cached_matrix: np.ndarray | None = None
    self._content_rect = rl.Rectangle()
    self._last_click_time = 0.0
    self._suppress_camera_for_cluster = False
    self._selector = DrivingViewSelector(True)
    self._reality_shown = False
    self._real_view = RealView(512)

    # Bookmark icon with swipe gesture
    self._bookmark_icon = BookmarkIcon(bookmark_callback)

    self._model_renderer = ModelRenderer()
    from openpilot.selfdrive.ui.layout_profile import device_layout
    self._scene_profile = device_layout("c4")
    self._hud_renderer = HudRenderer()
    self._alpamayo_caption = AlpamayoCaption()
    self._overlay_state = OverlayState()
    self._model_renderer._overlay_state = self._overlay_state
    self._hud_renderer._overlay_state = self._overlay_state
    self._vision_renderer = VisionRenderer()
    self._alert_renderer = AlertRenderer()
    self._driver_state_renderer = DriverPreview(compact=True)
    self._confidence_ball = ConfidenceBall()
    self._traffic_light = TrafficLight()
    self._offroad_label = UnifiedLabel(tr("start the car to\nuse openpilot"), 54, FontWeight.DISPLAY,
                                       text_color=rl.Color(255, 255, 255, int(255 * 0.9)),
                                       alignment=TextAlignment.CENTER,
                                       alignment_vertical=TextAlignmentVertical.MIDDLE)

    self._fade_texture = gui_app.texture("icons_mici/onroad/onroad_fade.png")
    self._fade_alpha_filter = FirstOrderFilter(0, 0.1, 1 / gui_app.target_fps)

    # debug
    self._pm = messaging.PubMaster(['uiDebug'])
    # uiDebug.plotMode용 ShowPlotMode 캐시 — 파일 읽기라 매 프레임 금지, ~2초 스로틀
    self._plot_mode = 0
    self._plot_mode_next_t = 0.0

  @cached_property
  def _reality(self):
    from openpilot.selfdrive.ui.onroad.reality_scene import RealityScene
    scene = RealityScene(self._scene_profile, font=gui_app.font(FontWeight.DISPLAY), translate=tr, compact_chase=True)
    scene.inset_map = False
    return scene

  def _refresh_plot_mode(self, now: float) -> None:
    if now < self._plot_mode_next_t:
      return
    self._plot_mode_next_t = now + 2.0
    try:
      self._plot_mode = min(max(ui_state.params.get_int("ShowPlotMode"), 0), 255)
    except Exception:
      self._plot_mode = 0

  def is_swiping_left(self) -> bool:
    """Check if currently swiping left (for scroller to disable)."""
    return self._bookmark_icon.is_swiping_left()

  def render_alert(self, rect) -> bool:
    return self._alert_renderer.render(rect)

  def set_cluster_hud_connected(self, connected: bool, show_camera: bool = False) -> None:
    self._suppress_camera_for_cluster = connected and not show_camera

  def _update_state(self):
    super()._update_state()

    # update offroad label
    if ui_state.panda_type == log.PandaState.PandaType.unknown:
      self._offroad_label.set_text(tr("system booting"))
    elif ui_state.ignition and not ui_state.started:
      self._offroad_label.set_text(tr("openpilot can't start\ncheck alerts"))
    else:
      self._offroad_label.set_text(tr("start the car to\nuse openpilot"))

  def _handle_mouse_press(self, mouse_pos: MousePos):
    if not self._selector.begin(mouse_pos):
      super()._handle_mouse_press(mouse_pos)

  def _handle_mouse_release(self, mouse_pos: MousePos):
    if self._selector.finish(mouse_pos, ui_state, not self._suppress_camera_for_cluster and self._alert_renderer.will_render()[0] is None):
      return
    if self._reality_shown and ui_state.started and not self._selector.open:
      # The first tap on the 3D view offers the other views, the next one leaves it as before.
      self._selector.reveal()
      return
    # Don't trigger click callback if bookmark was triggered
    if not self._bookmark_icon.interacting():
      super()._handle_mouse_release(mouse_pos)

  def _render(self, _):
    # plotMode 갱신(가끔 파일 읽기)은 drawTime 창 밖에서 — total을 오염시키지 않는다
    self._refresh_plot_mode(time.monotonic())
    start_draw = time.monotonic()
    timing = self._render_diagnostics
    timing.start()
    # 구간별 계측(계측 전용) — 렌더 호출 순서는 그대로, 각 구간 전후 monotonic만 잰다.
    # alert/extras처럼 흩어진 구간은 누적(+=). scissor begin/end는 raylib 배치 flush
    # 지점이라 특정 구간에 귀속시키지 않는다 — total과 구간 합의 차이(미귀속)로 남는다.
    cam_ms = model_ms = ds_ms = hud_ms = alert_ms = extras_ms = 0.0
    if not self._suppress_camera_for_cluster:
      self._switch_stream_if_needed(ui_state.sm)
      self._update_calibration()

    _t = time.monotonic()
    alert_to_render, not_animating_out = self._alert_renderer.will_render()
    alert_ms += (time.monotonic() - _t) * 1000.0
    view = ui_state.driving_scene_view
    reality = not self._suppress_camera_for_cluster and not GUARD.tripped() and (view in (0, 2, 3) or (view == -1 and bool(self._scene_profile["scene_style"])))
    self._reality_shown = reality
    # Keep the traffic-light / confidence rail outside both panes of the camera view. The 3D view uses the whole screen.
    available = self.rect.width - (0 if reality else SIDE_PANEL_WIDTH)
    split = (ui_state.started and not self._suppress_camera_for_cluster and alert_to_render is None and
             self._reality.update_map(ui_state, start_draw, split=True))
    road_width = available / 2 if split else available
    self._content_rect = rl.Rectangle(
      self.rect.x,
      self.rect.y,
      road_width,
      self.rect.height,
    )

    self._real_view.update(self, reality and view == 3, ui_state)
    # Enable scissor mode to clip all rendering within content rectangle boundaries
    # This creates a rendering viewport that prevents graphics from drawing outside the border
    rl.begin_scissor_mode(
      int(self._content_rect.x),
      int(self._content_rect.y),
      int(self._content_rect.width),
      int(self._content_rect.height)
    )

    road_view_mode = 1 if view == 1 else self._road_view_mode()
    _t = time.monotonic()
    if reality or self._suppress_camera_for_cluster or road_view_mode in (2, 3):
      rl.draw_rectangle_rec(self._content_rect, rl.BLACK)
    else:
      # Render the base camera view
      super()._render(self._content_rect)
      if ui_state.device_scene_dim:
        rl.draw_rectangle_rec(self._content_rect, rl.Color(11, 24, 21, 66))
    cam_ms = (time.monotonic() - _t) * 1000.0

    self._overlay_state.update(ui_state, self.client, self.stream_type, (self._suppress_camera_for_cluster, road_view_mode))

    if reality:
      _t = time.monotonic()
      road = self._content_rect
      if view == 2:
        # Leave the detector/source labels clear of the speed.
        road = rl.Rectangle(road.x + 116, road.y, road.width - 116, road.height)
      elif split:
        road = rl.Rectangle(road.x + road.width * .6 - self.rect.width * .34, road.y, self.rect.width * .78, road.height)
      else:
        road = rl.Rectangle(road.x + road.width * .09, road.y, road.width, road.height)
      self._reality.backdrop = self._content_rect
      timing.call("model", self._reality.draw, road, ui_state, view == 2)
      model_ms = (time.monotonic() - _t) * 1000.
    elif not self._suppress_camera_for_cluster and road_view_mode in (0, 2):
      # Draw all UI overlays
      _t = time.monotonic()
      timing.call('model', self._model_renderer.render, self._content_rect)
      model_ms = (time.monotonic() - _t) * 1000.0

    if view == -1 and not reality and not self._suppress_camera_for_cluster:
      # Fade out bottom of overlays for looks
      _t = time.monotonic()
      rl.draw_texture_ex(self._fade_texture, rl.Vector2(self._content_rect.x, self._content_rect.y), 0.0, 1.0, rl.WHITE)
      extras_ms += (time.monotonic() - _t) * 1000.0

    self._hud_renderer.set_can_draw_top_icons(alert_to_render is None)
    self._hud_renderer.set_wheel_critical_icon(alert_to_render is not None and not not_animating_out and
                                               alert_to_render.visual_alert == car.CarControl.HUDControl.VisualAlert.steerRequired)
    # TODO: have alert renderer draw offroad mici label below
    _t = time.monotonic()
    self._hud_renderer.reality_hud = reality
    self._hud_renderer.scene = self._reality if reality else None
    self._hud_renderer.pane = self._content_rect
    self._hud_renderer.picking = reality and self._selector.open
    self._vision_renderer.wide = reality
    if not (reality and split):  # the signs at the right are drawn over the map
      self._hud_renderer.render(self._content_rect)
    self._vision_renderer.render(self._content_rect)
    if ui_state.started and alert_to_render is None and not self._suppress_camera_for_cluster:
      self._alpamayo_caption.draw(self._content_rect, ui_state)
    self._selector.draw(self._content_rect, view if view >= 0 else (0 if reality else 1),
                        ui_state.started and not self._suppress_camera_for_cluster and alert_to_render is None and
                        (not reality or (self._selector.open and not split)),
                        area=scene_hud.selector_area(self._content_rect, scene_hud.scale(self._content_rect)) if reality else None)
    hud_ms = (time.monotonic() - _t) * 1000.0
    if ui_state.started:
      _t = time.monotonic()
      if reality and alert_to_render is not None:
        # White warnings have to be readable over the bright scene of the day as well.
        rl.draw_rectangle_rec(self._content_rect, rl.Color(8, 13, 18, int(170 * self._alert_renderer.visibility)))
      self._alert_renderer.render(self._content_rect)
      alert_ms += (time.monotonic() - _t) * 1000.0

    # Draw fake rounded border
    _t = time.monotonic()
    if not reality:
      rl.draw_rectangle_rounded_lines_ex(self._content_rect, 0.2 * 1.02, 10, 50, rl.BLACK)
    extras_ms += (time.monotonic() - _t) * 1000.0

    # End clipping region
    rl.end_scissor_mode()

    if split:
      self._reality.draw_split_map(rl.Rectangle(self.rect.x + road_width, self.rect.y, road_width, self.rect.height))
      self._vision_renderer.draw_split_status(rl.Rectangle(self.rect.x, self.rect.y, available, self.rect.height))
      if reality:
        full = rl.Rectangle(self.rect.x, self.rect.y, available, self.rect.height)
        self._hud_renderer.render(full)
        if self._selector.open:
          self._selector.draw(full, max(view, 0), True, area=scene_hud.selector_area(full, scene_hud.scale(full)))

    # Custom UI extension point - add custom overlays here
    # Use self._content_rect for positioning within camera bounds
    _t = time.monotonic()
    self._driver_state_renderer.theme = self._hud_renderer.theme if reality else None
    self._driver_state_renderer.draw_onroad(self.rect, alert_to_render is not None)
    ds_ms = (time.monotonic() - _t) * 1000.0
    _t = time.monotonic()
    if not reality:
      self._traffic_light.render(self.rect)
      if not self._traffic_light.is_visible():
        self._confidence_ball.render(self.rect)

    self._bookmark_icon.render(self.rect)

    # Draw darkened background and text if not onroad
    if not ui_state.started:
      rl.draw_rectangle(int(self.rect.x), int(self.rect.y), int(self.rect.width), int(self.rect.height), rl.Color(0, 0, 0, 175))
      self._offroad_label.render(self._content_rect)

    if gui_app.is_recording():
      x = int(self._content_rect.x + 16)
      y = int(self._content_rect.y + self._content_rect.height - 16)
      rl.draw_circle(x, y, 6, rl.Color(255, 0, 0, 220))
    extras_ms += (time.monotonic() - _t) * 1000.0

    # publish uiDebug
    msg = messaging.new_message('uiDebug', valid=True)
    ud = msg.uiDebug
    ud.drawTimeMillis = (time.monotonic() - start_draw) * 1000
    ud.cameraTimeMillis = cam_ms
    ud.modelTimeMillis = model_ms
    ud.driverStateTimeMillis = ds_ms
    ud.hudTimeMillis = hud_ms
    ud.alertTimeMillis = alert_ms
    ud.extrasTimeMillis = extras_ms
    ud.plotMode = self._plot_mode
    ud.recording = gui_app.is_recording()
    self._pm.send('uiDebug', msg)
    timing.values['native_draw'] = float(native_draw.active())
    timing.values['native_geometry'] = float(native_geometry.active())
    timing.values['native_text'] = float(native_text.active())
    timing.finish()

  def close(self):
    self._real_view.close()
    scene = self.__dict__.get('_reality')
    if scene is not None and scene.texture is not None:
      rl.unload_texture(scene.texture)
      scene.texture = None
      scene.image_time = 0
    self._alpamayo_caption.close()
    self._model_renderer._overlay.close()
    self._hud_renderer._overlay.close()
    if preview := getattr(self, '_driver_state_renderer', None):
      preview.close()
    super().close()

  def _road_view_mode(self):
    if not ui_state.started:
      return 0
    return max(0, min(ui_state.show_model_view, 3))

  def _switch_stream_if_needed(self, sm):
    if sm['selfdriveState'].experimentalMode and ui_state.driving_scene_view != 3 and WIDE_CAM in self.available_streams:
      v_ego = sm['carState'].vEgo
      if v_ego < WIDE_CAM_MAX_SPEED:
        target = WIDE_CAM
      elif v_ego > ROAD_CAM_MIN_SPEED:
        target = ROAD_CAM
      else:
        # Hysteresis zone - keep current stream
        target = self.stream_type
    else:
      target = ROAD_CAM

    if self.stream_type != target:
      self.switch_stream(target)

  def _update_calibration(self):
    # Update device camera if not already set
    sm = ui_state.sm
    if not self.device_camera and sm.seen['roadCameraState'] and sm.seen['deviceState']:
      self.device_camera = DEVICE_CAMERAS[(str(sm['deviceState'].deviceType), str(sm['roadCameraState'].sensor))]

    # Check if live calibration data is available and valid
    if not (sm.updated["liveCalibration"] and sm.valid['liveCalibration']):
      return

    calib = sm['liveCalibration']
    if len(calib.rpyCalib) != 3 or calib.calStatus != CALIBRATED:
      return

    # ---------------------------------------------------------
    pitch = math.degrees(calib.rpyCalib[1])
    yaw = math.degrees(calib.rpyCalib[2])

    position = f"{abs(pitch):.1f}° {'v' if pitch > 0 else '^'} {abs(yaw):.1f}° {'<' if yaw > 0 else '>'}"

    if position != self._last_device_position:
      self.params.put("DevicePosition", position)
      self._last_device_position = position
    # ---------------------------------------------------------

    # Update view_from_calib matrix
    device_from_calib = rot_from_euler(calib.rpyCalib)
    self.view_from_calib = view_frame_from_device_frame @ device_from_calib

    # Update wide calibration if available
    if hasattr(calib, 'wideFromDeviceEuler') and len(calib.wideFromDeviceEuler) == 3:
      wide_from_device = rot_from_euler(calib.wideFromDeviceEuler)
      self.view_from_wide_calib = view_frame_from_device_frame @ wide_from_device @ device_from_calib

  def _calc_frame_matrix(self, rect: rl.Rectangle) -> np.ndarray:
    # Get camera configuration
    # TODO: cache with vEgo?
    calib_time = ui_state.sm.recv_frame['liveCalibration']
    current_dims = (self._content_rect.width, self._content_rect.height)
    device_camera = self.device_camera or DEFAULT_DEVICE_CAMERA
    is_wide_camera = self.stream_type == WIDE_CAM
    intrinsic = device_camera.ecam.intrinsics if is_wide_camera else device_camera.fcam.intrinsics
    calibration = self.view_from_wide_calib if is_wide_camera else self.view_from_calib
    if is_wide_camera:
      zoom = 0.7 * 1.5
    else:
      zoom = np.interp(ui_state.sm['carState'].vEgo, [10, 30], [0.8, 1.0])

    # Calculate transforms for vanishing point
    inf_point = np.array([1000.0, 0.0, 0.0])
    calib_transform = intrinsic @ calibration
    kep = calib_transform @ inf_point

    # Calculate center points and dimensions
    x, y = self._content_rect.x, self._content_rect.y
    w, h = self._content_rect.width, self._content_rect.height
    cx, cy = intrinsic[0, 2], intrinsic[1, 2]

    # Calculate max allowed offsets with margins
    margin = 5
    max_x_offset = cx * zoom - w / 2 - margin
    max_y_offset = cy * zoom - h / 2 - margin

    # Calculate and clamp offsets to prevent out-of-bounds issues
    try:
      if abs(kep[2]) > 1e-6:
        x_offset = np.clip((kep[0] / kep[2] - cx) * zoom, -max_x_offset, max_x_offset)
        y_offset = np.clip((kep[1] / kep[2] - cy) * zoom + CAM_Y_OFFSET, -max_y_offset, max_y_offset)
      else:
        x_offset, y_offset = 0, 0
    except (ZeroDivisionError, OverflowError):
      x_offset, y_offset = 0, 0

    # Cache the computed transformation matrix to avoid recalculations
    self._last_calib_time = calib_time
    self._last_rect_dims = current_dims
    self._last_stream_type = self.stream_type
    self._cached_matrix = np.array([
      [zoom * 2 * cx / w, 0, -x_offset / w * 2],
      [0, zoom * 2 * cy / h, -y_offset / h * 2],
      [0, 0, 1.0]
    ])

    video_transform = np.array([
      [zoom, 0.0, (w / 2 + x - x_offset) - (cx * zoom)],
      [0.0, zoom, (h / 2 + y - y_offset) - (cy * zoom)],
      [0.0, 0.0, 1.0]
    ])
    self._model_renderer.set_transform(video_transform @ calib_transform)

    return self._cached_matrix


if __name__ == "__main__":
  gui_app.init_window("OnRoad Camera View")
  road_camera_view = AugmentedRoadView(lambda: None, stream_type=ROAD_CAM)
  print("***press space to switch camera view***")
  try:
    for _ in gui_app.render():
      ui_state.update()
      if rl.is_key_released(rl.KeyboardKey.KEY_SPACE):
        if WIDE_CAM in road_camera_view.available_streams:
          stream = ROAD_CAM if road_camera_view.stream_type == WIDE_CAM else WIDE_CAM
          road_camera_view.switch_stream(stream)
      road_camera_view.render(rl.Rectangle(0, 0, gui_app.width, gui_app.height))
  finally:
    road_camera_view.close()
