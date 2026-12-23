"""Keep following the measured vehicle ahead when a visual range jump selects a farther one.

A model can place a hard braking lead tens of metres too far for a few frames. The matcher then
prefers whatever the radar sees at that distance. The nearer vehicle has not gone: its own track is
still measured, in our path and moving as a vehicle can.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import replace
from typing import Any

from openpilot.selfdrive.carrot.radar_motion.predictor import project_to_model_path
from openpilot.selfdrive.carrot.radar_motion.primary import RadarPointSnapshot, VisionRadarMatch

CONFIRM_S = 0.5              # followed this long before it can be held
NO_VISION_S = 1.5            # without any agreeing visual range
MAX_GAP_S = 0.15
MAX_RANGE_ERROR_M = 1.5
MAX_LATERAL_JUMP_M = 0.75
MAX_DPATH_M = 1.2
MAX_ACCEL_MPS2 = 15.0        # a track that slides onto something else changes its speed faster
SPEED_NOISE_MPS = 1.0
MIN_FARTHER_M = 2.5
VISION_RANGE_FRACTION = 0.2


class NearLeadHold:
  def __init__(self) -> None:
    self.reset()

  def reset(self) -> None:
    self.last: VisionRadarMatch | None = None
    self.time_s = 0.0
    self.followed_s = 0.0
    self.supported_s = 0.0

  def _current(self, time_s: float, points: Iterable[RadarPointSnapshot], path: Sequence[tuple[float, float]]) -> VisionRadarMatch | None:
    """The followed vehicle in this frame, if its track continues physically."""
    if self.last is None:
      return None
    old, dt = self.last.point, time_s - self.time_s
    if not 0.0 < dt <= MAX_GAP_S:
      return None
    point = next((p for p in points if (p.source, p.track_id) == (old.source, old.track_id)), None)
    if point is None or not point.measured or point.d_rel <= 0.5:
      return None
    if (abs(point.d_rel - (old.d_rel + old.v_rel * dt)) > MAX_RANGE_ERROR_M or abs(point.y_rel - old.y_rel) > MAX_LATERAL_JUMP_M
        or abs(point.v_lead - old.v_lead) > SPEED_NOISE_MPS + MAX_ACCEL_MPS2 * dt):
      return None
    d_path = project_to_model_path(path, point.d_rel, point.y_rel).d_path
    return replace(self.last, point=point, d_path=d_path) if abs(d_path) <= MAX_DPATH_M else None

  def update(self, time_s: float, v_ego: float, match: VisionRadarMatch | None, vision_lead: dict[str, Any] | None,
             points: Iterable[RadarPointSnapshot], path: Sequence[tuple[float, float]]) -> VisionRadarMatch | None:
    current, dt = self._current(time_s, points, path), time_s - self.time_s
    same = match is not None and current is not None and (match.point.source, match.point.track_id) == (current.point.source, current.point.track_id)
    if same:
      # Frames accepted without visual probability continue the track but do not confirm it.
      if match.probability > 0.0:
        self.last, self.supported_s = match, time_s
      else:
        self.last = replace(match, probability=self.last.probability, score=self.last.score)
      self.time_s, self.followed_s = time_s, self.followed_s + dt
      return match

    if current is not None and self.followed_s >= CONFIRM_S:
      point = current.point
      vision_range = vision_lead["dRel"] if vision_lead is not None else None
      if vision_range is not None and abs(vision_range - point.d_rel) <= max(MIN_FARTHER_M, VISION_RANGE_FRACTION * point.d_rel):
        self.supported_s = time_s
      farther = (match.point.d_rel > point.d_rel + MIN_FARTHER_M if match is not None else
                 # A nearer visual vehicle can have moved in between.
                 vision_range is None or vision_range > point.d_rel - MIN_FARTHER_M)
      relevant = point.v_lead < v_ego - 0.3 or point.d_rel <= 6.0 + 1.5 * v_ego
      if farther and relevant and time_s - self.supported_s <= NO_VISION_S:
        self.last, self.time_s = current, time_s
        self.followed_s += dt
        return current

    self.reset()
    if match is not None and match.point.source == "frontRadar" and match.point.measured and match.probability > 0.0 and abs(match.d_path) <= MAX_DPATH_M:
      self.last, self.time_s, self.supported_s = match, time_s, time_s
    return match
