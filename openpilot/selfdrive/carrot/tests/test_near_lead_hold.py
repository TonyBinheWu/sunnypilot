"""The measured lead stays selected when the model places it far too far away (KIA_SORENTO_2024, 2026-12-23)."""
import pytest

from openpilot.selfdrive.carrot.radar_motion.near_lead_hold import NearLeadHold
from openpilot.selfdrive.carrot.radar_motion.primary import RadarPointSnapshot, VisionRadarMatch

PATH = tuple((float(x), 0.) for x in range(0, 101, 5))
V_EGO, DT = 7.4, .05


def point(track, d, v, y=0.):
  return RadarPointSnapshot(track_id=track, source='frontRadar', d_rel=d, y_rel=y, v_rel=v - V_EGO, a_rel=0., yv_rel=0.,
                            v_lead=v, a_lead=0., j_lead=0., measured=True)


def match(p, probability=1.):
  return VisionRadarMatch(point=p, probability=probability, score=1., d_path=0.)


class Drive:
  def __init__(self, follow=1.):
    self.hold, self.t, self.d = NearLeadHold(), 0., 16.
    for _ in range(round(follow / DT)):
      self.step(7.4)
    self.v = 7.4

  def step(self, v, selected=51, *, vision=None, y=0., d=None, extra=()):
    self.t += DT
    self.d = self.d + (v - V_EGO) * DT if d is None else d
    points = {51: point(51, self.d, v, y), 32: point(32, 33., 8.3), 50: point(50, 22., 0.), **{p.track_id: p for p in extra}}
    result = self.hold.update(self.t, V_EGO, match(points[selected]) if selected else None,
                              None if vision is None else {'dRel': vision}, list(points.values()), PATH)
    return result and result.point.track_id


def test_braking_lead_is_kept_through_the_recorded_jump():
  drive, v = Drive(), 7.4
  for selected, vision in [(32, 31.)] * 4 + [(None, 24.)] * 3 + [(50, 14.)] * 40:
    v = max(0., v - .35)
    assert drive.step(v, selected, vision=vision) == 51


@pytest.mark.parametrize('case', ['left lane', 'slid onto another object', 'jumped', 'lost', 'opening'])
def test_vehicle_that_is_gone_is_released(case):
  drive = Drive()
  assert drive.step(6., 32, vision=33.) == 51
  if case == 'left lane':
    for i in range(1, 8):
      result = drive.step(6., 32, vision=33., y=.3 * i)
  elif case == 'slid onto another object':
    result = drive.step(0., 32, vision=33.)
  elif case == 'jumped':
    result = drive.step(6., 32, vision=33., d=12.)
  elif case == 'lost':
    drive.t += .2
    result = drive.step(6., 32, vision=33.)
  else:
    drive.d = 40.
    drive.hold.reset()
    result = drive.step(12., 32, vision=33.)
  assert result == 32


def test_hold_needs_a_confirmed_vehicle_and_ends_without_visual_agreement():
  assert Drive(follow=.2).step(6., 32, vision=33.) == 32
  drive = Drive()
  held = [drive.step(6.9, 32, vision=33.) for _ in range(60)]
  assert held[:28] == [51] * 28 and held[-1] == 32


def test_nearer_vehicle_always_takes_over():
  drive = Drive()
  assert drive.step(6., 60, vision=8., extra=(point(60, 8., 6.),)) == 60
  assert Drive().step(6., None, vision=8.) is None  # seen by the camera only, moved in between
