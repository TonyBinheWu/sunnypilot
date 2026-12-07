from types import SimpleNamespace

import pytest
from opendbc.car.hyundai.values import CAR, HyundaiFlags
from openpilot.cereal import log
from openpilot.selfdrive.car.kia_cluster_scene import enabled, scene_slots
from openpilot.selfdrive.ui.onroad.scene_objects import cluster_observations


NOW = 3_000_000_000
BOOT = 8_000_000_000


def camera(objects, **extra):
  return cluster_observations(dict(eof=NOW, bootEof=BOOT, objects=objects, **extra), NOW/1e9, BOOT/1e9)


def test_camera_scene_to_cluster_positions_and_expiry():
  msg = camera([("motorcycle", 5.52, -3., None), ("truck", 6.52, -3.2, None), ("person", 4.52, .4, None),
                ("car", 4.02, 3., None)], unplaced={"car": 5})
  slots = scene_slots(msg, None, None, None, NOW, BOOT)
  for name, distance, lateral, kind in (("LF", 4, 3, "motorcycle"), ("FF", 3, .4, "person"), ("RF", 2.5, 3, "car")):
    assert slots[name][:2] == pytest.approx((distance, lateral))
    assert slots[name][2] == kind
  for now, boot in ((NOW-1, BOOT), (NOW+650_000_000, BOOT), (NOW, BOOT+650_000_000)):
    assert not scene_slots(msg, None, None, None, now, boot)
  assert not scene_slots(camera([], unplaced={"person": 6}), None, None, None, NOW, BOOT)


def test_radar_keeps_measured_rear_ranges_and_drops_clipped_points():
  from opendbc.car import structs
  msg = log.Event.new_message(logMonoTime=NOW, valid=True)
  msg.liveTracks = structs.RadarData(hasDisplayData=True, cornerScanMonoTime=NOW, displayPoints=[
    dict(dRel=d, yRel=y, measured=measured, radarSource="corner180") for d, y, measured in
    [(-3, 3, True), (-4, -2, True), (.2, 2, True), (0, -3, True), (2, 2.8, False), (-25, 1.7, True), (-1, 0, True)]])
  assert scene_slots(None, msg, None, None, NOW) == {"LR": (3, 3, "box"), "RR": (4, 2, "box")}
  assert not scene_slots(None, msg, None, None, NOW+350_000_000)
  msg.liveTracks.errors.canError = True
  assert not scene_slots(None, msg, None, None, NOW)


def test_distant_positions_follow_observed_curved_lanes():
  model = log.ModelDataV2.new_message(timestampEof=NOW)
  model.laneLineProbs = [.9]*4
  model.laneLines = [dict(x=[0, 30], y=[y, y+3.]) for y in (-5.4, -1.8, 1.8, 5.4)]
  msg = camera([("car", 30., 2.8, None), ("truck", 30., 6.4, None), ("car", 25., 15., None)])
  slots = scene_slots(msg, None, model, None, NOW)
  assert slots["FF"][:2] == pytest.approx((28.48, -.2))
  assert slots["RF"][:2] == pytest.approx((28.48, 6.4))
  assert set(slots) == {"FF", "RF"}
  assert not scene_slots(msg, None, model, None, NOW+250_000_000)


def test_default_kia_scope():
  params = SimpleNamespace(get=lambda key, return_default: key == "KiaClusterSceneObjects" and return_default)
  flags = HyundaiFlags.CANFD | HyundaiFlags.CAMERA_SCC
  cp = SimpleNamespace(carFingerprint=CAR.KIA_SORENTO_2024, brand="hyundai", openpilotLongitudinalControl=True, flags=flags, passive=False)
  assert enabled(cp, params)
  assert not enabled(cp, SimpleNamespace(get=lambda *a, **kw: False))
  cp.carFingerprint = CAR.HYUNDAI_IONIQ_5
  assert not enabled(cp, params)
  cp.carFingerprint, cp.flags = CAR.KIA_EV6, HyundaiFlags.CANFD | HyundaiFlags.CANFD_HDA2
  assert enabled(cp, params)
  cp.passive = True
  assert not enabled(cp, params)
