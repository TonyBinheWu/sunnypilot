"""Gives the camera's pictures to the real scene while that view is chosen."""
import time

from msgq.visionipc import VisionStreamType
from opendbc.car.moving_contacts import turn_rate
from openpilot.common.transformations.camera import DEVICE_CAMERAS
from openpilot.selfdrive.ui.onroad.scene_guard import guarded
from openpilot.selfdrive.ui.onroad.scene_real import RealRoad, camera_rows

CAMERA_HEIGHT = 1.22  # m, until the calibration tells it


class RealView:
  def __init__(self, size):
    self.size = size
    self.road = None

  @guarded
  def update(self, view, wanted, state):
    """view: the CameraView. Called before anything is drawn, outside of a scissor area."""
    scene = view._reality if wanted else view.__dict__.get('_reality')
    if not wanted or not state.started:
      if self.road is not None:
        self.close()
      if scene is not None:
        scene.real = None
      return
    from openpilot.selfdrive.ui.onroad.reality_scene import fresh
    now, sm = time.monotonic(), state.sm
    if self.road is None:
      self.road = RealRoad(self.size)
    scene.real = self.road
    model = sm['modelV2'] if fresh(state, 'modelV2', .5, now) else None
    if self.road.guard.update(state.started_frame, model.frameDropPerc if model is not None else None, now) or self.road.failed:
      return
    before = view.frame
    picture = view.picture()
    if picture is None or not fresh(state, 'carState', .5, now) or view.stream_type != VisionStreamType.VISION_STREAM_ROAD:
      return
    if view.frame is before and self.road.show is not None:
      return
    car = sm['carState']
    device = view.device_camera or DEVICE_CAMERAS['tici', 'ar0231']
    height = sm['liveCalibration'].height
    height = height[0] if len(height) and .8 < height[0] < 2.2 else CAMERA_HEIGHT
    rows = camera_rows(view.view_from_calib, device.fcam.intrinsics, device.fcam.width, device.fcam.height, height)
    speed = -car.vEgo if car.gearShifter == 'reverse' else car.vEgo
    self.road.update(now, state.started_frame, view.client.timestamp_eof * 1e-9, rows, *picture, speed,
                     -turn_rate(speed, car.steeringAngleDeg), model, scene.seen_vehicles)

  def close(self):
    if self.road is not None:
      self.road.close()
      self.road = None
