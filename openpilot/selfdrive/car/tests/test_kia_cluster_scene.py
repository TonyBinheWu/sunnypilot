from types import SimpleNamespace

import pytest
from opendbc.can import CANPacker
from opendbc.car.hyundai.hyundaicanfd import hkg_can_fd_checksum
from opendbc.car.hyundai.values import CAR, HyundaiExtFlags, HyundaiFlags
from openpilot.cereal import log
from openpilot.selfdrive.car.kia_cluster_scene import SceneMemory, SteadySlots, _snap, auto_receivers, enabled, scene_slots
from openpilot.selfdrive.ui.onroad.scene_objects import cluster_observations


NOW = 3_000_000_000
BOOT = 8_000_000_000


@pytest.mark.parametrize('platform', [CAR.KIA_EV6, CAR.KIA_EV6_PE, CAR.KIA_SORENTO_2024, CAR.KIA_EV9, CAR.KIA_CARNIVAL_4TH_GEN])
@pytest.mark.parametrize('family,flag', [(0x180, HyundaiExtFlags.CORNER_RADAR_OBJECTS_180), (0x235, HyundaiExtFlags.CORNER_RADAR_OBJECTS_235)])
def test_auto_corner_display_requires_valid_scans(platform, family, flag):
  cp = SimpleNamespace(carFingerprint=platform, flags=HyundaiFlags.CANFD | HyundaiFlags.CANFD_HDA2, extFlags=flag)
  bus = SimpleNamespace(ACAN=4, ECAN=5, CAM=6)
  receiver, = auto_receivers(cp, bus)
  packer = CANPacker(f'hyundai_canfd_corner_radar_{family:x}_generated')
  model = log.ModelDataV2.new_message(timestampEof=NOW)
  model.laneLineProbs = [.95]*4
  model.laneLines = [dict(x=[0., 50.], y=[y, y]) for y in (-5.4, -1.8, 1.8, 5.4)]
  car = SimpleNamespace(vEgo=10., canValid=True, canTimeout=False)
  prefix = 'SLOT1_' if family == 0x180 else 'OBJ_'
  target = dict(QUAL_LEVEL=35, AGE=16, OBJECT_ID=1, REL_POS_X=12., REL_POS_Y=3.5, REL_VEL_X=1.)
  for i in range(4):
    t = NOW + i*30_000_000
    frames = []
    for addr in range(family, family + (5 if family == 0x180 else 20)):
      fields = {prefix+k: v for k, v in target.items()} if addr == family else {}
      _, data, _ = packer.make_can_msg(addr, bus.ACAN, fields)
      wire = bytearray(data)
      wire[2] = i
      wire[:2] = hkg_can_fd_checksum(addr, None, wire).to_bytes(2, 'little')
      if i == 1 and addr == family:
        wire[0] ^= 1
      frames.append((addr, bytes(wire), bus.ACAN))
    receiver.update([(t, frames)], model, car, t)
    slots = scene_slots(None, None, model, None, t, receivers=(receiver,), adrv_only=True)
    assert set(slots) == ({'LF'} if i == 3 else set())
  assert slots['LF'][:2] == pytest.approx((12., 3.5), abs=.1)
  assert not scene_slots(None, None, model, None, t+150_000_001, receivers=(receiver,))


def test_auto_corner_platform_and_bus_selection():
  cp = SimpleNamespace(carFingerprint=CAR.KIA_EV6, flags=HyundaiFlags.CANFD | HyundaiFlags.CANFD_HDA2, extFlags=0)
  bus = SimpleNamespace(ACAN=1, ECAN=0, CAM=2)
  assert not tuple(auto_receivers(cp, bus))
  for source, expected in [(0, {1, 2}), (HyundaiExtFlags.CORNER_180_CAM, {2}), (HyundaiExtFlags.CORNER_180_ACAN, {1})]:
    cp.extFlags = HyundaiExtFlags.CORNER_RADAR_OBJECTS_180 | source
    receiver, = auto_receivers(cp, bus)
    assert set(receiver.pending) == expected
  cp.carFingerprint = CAR.HYUNDAI_IONIQ_5
  assert not tuple(auto_receivers(cp, bus))
  cp.carFingerprint, cp.flags = CAR.KIA_EV6, HyundaiFlags.CANFD
  assert not tuple(auto_receivers(cp, bus))


def camera(objects, **extra):
  return cluster_observations(dict(eof=NOW, bootEof=BOOT, objects=objects, **extra), NOW/1e9, BOOT/1e9)


def test_ev6_measured_rear_range_and_icon_offset():
  tracks = log.Event.new_message(logMonoTime=NOW, valid=True)
  radar = tracks.init('liveTracks')
  radar.hasDisplayData = True
  radar.displayPoints = [
    dict(radarSource='corner430', trackId=2000, measured=True, dRel=-25., yRel=2.1),
    dict(radarSource='corner430', trackId=2001, measured=True, dRel=-19., yRel=-4.1),
  ]
  scene = camera([("car", 6., -3., None)])
  slots = scene_slots(scene, tracks, None, None, NOW, BOOT, adrv_only=True, side_icon_spacing=True)
  assert slots['LR'] == (24.8, 2.7, 'scan')
  assert slots['RR'][:2] == pytest.approx((19., 3.6))
  assert slots['LF'] == (4.48, 3., 'car')
  assert tracks.liveTracks.displayPoints[0].dRel == -25.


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


@pytest.mark.parametrize('dedicated,source', [(False, 'corner180'), (True, 'corner235')])
@pytest.mark.parametrize('supports_clock', [False, True])
@pytest.mark.parametrize('age,publication_age,visible', [
  (150_000_000, 0, True), (150_000_001, 0, False), (NOW, 0, False),
  (0, 1, False), (0, -1, False), (NOW, 350_000_000, False),
])
def test_cluster_filters_republished_corner_scan(dedicated, source, supports_clock, age, publication_age, visible):
  tracks = log.Event.new_message(logMonoTime=NOW - publication_age, valid=True)
  data = tracks.init('liveTracks')
  data.cornerScanMonoTime = NOW - age
  data.hasCornerScanClock = supports_clock
  data.hasDisplayData = dedicated
  contacts = [dict(radarSource=source, dRel=4., yRel=3., measured=True),
              dict(radarSource='corner430', dRel=5., yRel=-3., measured=True)]
  if dedicated:
    data.displayPoints = contacts
    data.points = [dict(contacts[0], dRel=1.)]
  else:
    data.points = contacts
  expected = {'RF': (5., 3., 'box')} if 0 <= publication_age < 350_000_000 else {}
  if visible or (not supports_clock and age == NOW and publication_age == 0):
    expected['LF'] = (4., 3., 'box')
  assert scene_slots(None, tracks, None, None, NOW) == expected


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


def test_rear_scan_expires_without_refresh_and_yields_to_near_corner():
  event = log.Event.new_message(logMonoTime=NOW, valid=True)
  data = event.init('liveTracks')
  data.hasDisplayData = True
  data.displayPoints = [dict(radarSource='corner430', trackId=2000, dRel=-3., yRel=3., measured=True),
                        dict(radarSource='corner430', trackId=2001, dRel=2., yRel=-3., measured=True)]
  assert scene_slots(None, event, None, None, NOW) == {'LR': (3., 3., 'scan'), 'RF': (2., 3., 'scan')}
  assert not scene_slots(None, event, None, None, NOW + 150_000_000)
  data.errors.canError = True
  assert not scene_slots(None, event, None, None, NOW)
  data.errors.canError = False
  data.displayPoints[1].yRel = 3
  assert set(scene_slots(None, event, None, None, NOW)) == {'LR'}
  data.displayPoints[1].radarSource = 'corner235'
  data.displayPoints[1].dRel = -8
  assert scene_slots(None, event, None, None, NOW)['LR'] == (8., 3., 'box')
  data.displayPoints[1].dRel = -9
  assert scene_slots(None, event, None, None, NOW)['LR'] == (3., 3., 'scan')


def test_scan_and_camera_keep_distinct_neighbors_and_merge_at_the_crossing():
  tracks = log.Event.new_message(logMonoTime=NOW, valid=True)
  data = tracks.init('liveTracks')
  data.hasDisplayData = True
  data.displayPoints = [dict(radarSource='corner430', trackId=2000, dRel=-4., yRel=3., measured=True),
                        dict(radarSource='corner430', trackId=2001, dRel=-5., yRel=-3., measured=True)]
  msg = camera([('truck', 2.52, -3.2, None), ('car', 6.52, 3., None)])
  slots = scene_slots(msg, tracks, None, None, NOW, BOOT)
  assert {k: v[2] for k, v in slots.items()} == {'LF': 'truck', 'LR': 'scan', 'RF': 'car', 'RR': 'scan'}
  data.displayPoints[0].dRel = -.5
  slots = scene_slots(msg, tracks, None, None, NOW, BOOT)
  assert 'LF' not in slots and slots['LR'] == (.5, 3., 'truck')
  assert scene_slots(msg, tracks, None, None, NOW, BOOT, adrv_only=True)['LR'] == (.5, 3., 'scan')
  data.displayPoints[0].dRel = 1.5
  slots = scene_slots(msg, tracks, None, None, NOW, BOOT)
  assert 'LR' not in slots and slots['LF'] == (1.5, 3., 'truck')
  assert set(scene_slots(msg, tracks, None, None, NOW + 150_000_000, BOOT)) == {'LF', 'RF'}


def test_scan_pairs_nearest_fresh_corner_and_uses_camera_class():
  tracks = log.Event.new_message(logMonoTime=NOW, valid=True)
  data = tracks.init('liveTracks')
  data.hasDisplayData = data.hasCornerScanClock = True
  data.cornerScanMonoTime = NOW
  data.displayPoints = [dict(radarSource='corner430', trackId=2000, dRel=2., yRel=3., measured=True),
                        dict(radarSource='corner180', trackId=1100, dRel=6., yRel=3., measured=True),
                        dict(radarSource='corner235', trackId=1200, dRel=4.4, yRel=3.8, measured=True)]
  msg = camera([('truck', 5.52, -3.5, None), ('car', 4.52, 3., None)])
  slots = scene_slots(msg, tracks, None, None, NOW, BOOT)
  assert slots['LF'][:2] == pytest.approx((3.5, 3.5))
  assert slots['LF'][2] == 'truck' and slots['RF'][2] == 'car'
  data.cornerScanMonoTime = NOW - 150_000_001
  assert scene_slots(None, tracks, None, None, NOW, BOOT) == {'LF': (2., 3., 'scan')}


def test_model_lead_and_rear_scan_do_not_duplicate_or_hide_separate_front_neighbor():
  tracks = log.Event.new_message(logMonoTime=NOW, valid=True)
  data = tracks.init('liveTracks')
  data.hasDisplayData = True
  data.displayPoints = [dict(radarSource='corner430', trackId=2001, dRel=-.5, yRel=-3., measured=True)]
  model = log.ModelDataV2.new_message(timestampEof=NOW)
  model.leadsV3 = [dict(prob=.95, x=[2.52], y=[3.]), dict(prob=.95, x=[7.02], y=[3.])]
  slots = scene_slots(None, tracks, model, None, NOW, adrv_only=True)
  assert slots['RR'] == (.5, 3., 'scan') and slots['RF'][0] == pytest.approx(5.5)


def test_same_frame_camera_and_scan_on_ev6_adrv():
  from opendbc.can import CANPacker, CANParser
  from opendbc.car.hyundai.hyundaicanfd import _ev6_three_lane_message

  tracks = log.Event.new_message(logMonoTime=NOW, valid=True)
  data = tracks.init('liveTracks')
  data.hasDisplayData = True
  data.displayPoints = [dict(radarSource='corner430', trackId=2000, dRel=-4., yRel=3., measured=True),
                        dict(radarSource='corner430', trackId=2001, dRel=-5., yRel=-3., measured=True)]
  model = log.ModelDataV2.new_message(timestampEof=NOW)
  model.leadsV3 = [dict(prob=.95, x=[7.02], y=[3.])]
  msg = camera([('truck', 5.52, -3., None)])
  slots = scene_slots(msg, tracks, model, None, NOW, BOOT, adrv_only=True)
  packer = CANPacker('hyundai_canfd_generated')
  parser = CANParser('hyundai_canfd_generated', [('ADRV_0x1ea', 20)], 1)
  frames = _ev6_three_lane_message(packer, 1, parser, NOW, None, scene_slots=slots)
  assert parser.update([NOW, frames]) == {0x1ea}
  decoded = parser.vl['ADRV_0x1ea']
  for side, distance in zip(('LF', 'RF', 'LR', 'RR'), (4., 5.5, 4., 5.), strict=True):
    assert decoded[side+'_DETECT'] == 1
    assert decoded[side+'_DETECT_DISTANCE'] == pytest.approx(distance)


@pytest.mark.parametrize('camera_wiring', [False, True])
def test_ev6_both_rear_slots_with_distinct_right_front_and_no_cruise(camera_wiring):
  from opendbc.can import CANPacker, CANParser
  from opendbc.car.hyundai.hyundaicanfd import _ev6_three_lane_message
  from opendbc.car.hyundai.rear_scan import RearScanTracker
  from opendbc.car.hyundai.tests.test_kia_rear_scan import cycle

  acan, ecan = int(camera_wiring), int(not camera_wiring)
  tracker = RearScanTracker(acan, ecan, ev6=True)
  for i in range(3):
    _, batch = cycle(i, acan=acan, ecan=ecan)
    tracker.update([(NOW - (2-i)*50_000_000, batch)])
  tracks = log.Event.new_message(logMonoTime=NOW, valid=True)
  tracker.publish(tracks.init('liveTracks'), 10.)
  assert not tracks.liveTracks.points
  msg = camera([('car', 6.52, 3., None)])
  radar = log.RadarState.new_message(mdMonoTime=NOW)
  if not camera_wiring:
    # The generated ADRV frame rejects generic rear boxes. They must not
    # displace the confirmed left and right measurements before packing.
    radar.leadsLeft = [dict(status=True, radar=True, dRel=-9., yRel=3.)]
    radar.leadsRight = [dict(status=True, radar=True, dRel=-9., yRel=-3.)]
  slots = scene_slots(msg, tracks, None, radar, NOW, BOOT, adrv_only=not camera_wiring)
  packer = CANPacker('hyundai_canfd_generated')
  name = 'ADRV_0x1ea'
  parser = CANParser('hyundai_canfd_generated', [(name, 20)], 2 if camera_wiring else ecan)
  if camera_wiring:
    parser.update([NOW, [packer.make_can_msg(name, 2, {})]])
  frames = _ev6_three_lane_message(packer, ecan, parser, NOW, None, camera=camera_wiring, scene_slots=slots)
  output = CANParser('hyundai_canfd_generated', [(name, 20)], ecan)
  assert output.update([NOW, frames]) == {0x1ea}
  fields = output.vl[name]
  assert [fields[s+'_DETECT'] for s in ('LF', 'LR', 'RF', 'RR')] == [0, 1, 1, 1]
  assert fields['LR_DETECT_DISTANCE'] == fields['RR_DETECT_DISTANCE'] == pytest.approx(5.8, abs=.11)
  assert fields['RF_DETECT_DISTANCE'] == pytest.approx(5.)
  assert not fields['LEFT_BLINK_HOLD'] and not fields['RIGHT_BLINK_HOLD']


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


def test_adjacent_radar_tracks_fill_four_distinct_slots_through_missing_outer_stripes():
  model = log.ModelDataV2.new_message(timestampEof=NOW)
  model.laneLineProbs = [.1, .95, .95, .1]
  model.laneLines = [dict(x=[0, 50], y=[y, y+1.]) for y in (-5.4, -1.8, 1.8, 5.4)]
  radar = log.RadarState.new_message(mdMonoTime=NOW)
  def target(d, y, measured=True):
    return dict(status=True, radar=measured, dRel=d, yRel=y)
  radar.leadsLeft = [target(-11, 3), target(17, 3), target(9, 3, False)]
  radar.leadsRight = [target(-16, -3), target(12, -4), target(8, -8)]
  slots = scene_slots(None, None, model, radar, NOW)
  assert {k: v[0] for k, v in slots.items()} == {"LR": 11, "RR": 16, "LF": 17, "RF": 12}
  model.laneLineProbs = [.1, .1, .95, .1]
  assert set(scene_slots(None, None, model, radar, NOW)) == {"LR", "RR"}


def test_ev6_adrv_keeps_all_four_corner_targets_when_camera_sees_riders():
  tracks = log.Event.new_message(valid=True, logMonoTime=NOW)
  data = tracks.init('liveTracks')
  data.hasDisplayData = True
  data.displayPoints = [dict(radarSource='corner430', measured=True, dRel=d, yRel=y)
                        for d, y in ((4, 3), (5, -3), (-8, 3), (-9, -3))]
  msg = camera([('motorcycle', 5.52, -3., None), ('person', 4.52, 3., None)])
  slots = scene_slots(msg, tracks, None, None, NOW, BOOT, adrv_only=True)
  assert slots == {'LF': (4., 3., 'box'), 'RF': (5., 3., 'box'),
                   'LR': (8., 3., 'box'), 'RR': (9., 3., 'box')}
  assert not scene_slots(msg, None, None, None, NOW, BOOT, adrv_only=True)
  assert scene_slots(msg, tracks, None, None, NOW, BOOT)['LF'][2] == 'motorcycle'


def test_vehicles_directly_behind_are_not_sent_to_the_factory_cluster():
  from opendbc.car import structs
  from openpilot.selfdrive.ui.driving_intent import corner_observations
  data = structs.RadarData(hasDisplayData=True, displayPoints=[
    structs.RadarData.RadarPoint(radarSource='corner430', trackId=2100, dRel=-9., yRel=.2, measured=True),
    structs.RadarData.RadarPoint(radarSource='corner430', trackId=2101, dRel=-7., yRel=3.4, measured=True)])
  assert len(corner_observations(data, NOW * 1e-9)[0]) == 2
  assert corner_observations(data, NOW * 1e-9, include_scans=False)[0] == ()


def test_rear_zones_of_the_sorento_fill_free_rear_slots():
  from openpilot.selfdrive.car.kia_cluster_scene import REAR_ZONE, RearZones, has_rear_zones
  cp = SimpleNamespace(carFingerprint=CAR.KIA_SORENTO_2024, flags=HyundaiFlags.CANFD | HyundaiFlags.CAMERA_SCC, extFlags=0, enableBsm=True)
  assert has_rear_zones(cp)
  assert not has_rear_zones(SimpleNamespace(**{**vars(cp), 'enableBsm': False}))
  assert not has_rear_zones(SimpleNamespace(**{**vars(cp), 'extFlags': int(HyundaiExtFlags.CORNER_RADAR_OBJECTS_180)}))
  assert not has_rear_zones(SimpleNamespace(**{**vars(cp), 'carFingerprint': CAR.KIA_EV6}))

  name = 'BLINDSPOTS_REAR_CORNERS'
  parser = SimpleNamespace(ts_nanos={name: {'COUNTER': 0}}, vl={name: dict.fromkeys(sum(RearZones.FIELDS.values(), ()), 0)})
  zones, ms = RearZones(), 1_000_000

  def step(at, fresh=True, **fields):
    parser.vl[name].update(fields)
    if fresh:
      parser.ts_nanos[name]['COUNTER'] = NOW + at * ms
    return zones.update(parser, NOW + at * ms)

  assert zones.update(None, NOW) == () == step(0) == step(50, INDICATOR_RIGHT_THREE=1)  # a single report is not enough
  assert step(150) == ('R',) == step(200, INDICATOR_RIGHT_THREE=0) == step(700)
  assert step(800) == ()
  assert step(850, INDICATOR_LEFT_FOUR=1) == () and step(950) == ('L',)
  assert step(1300, fresh=False) == ()  # an old report says nothing

  assert scene_slots(None, None, None, None, NOW, rear_zones=('L', 'R')) == {'LR': (*REAR_ZONE, 'box'), 'RR': (*REAR_ZONE, 'box')}
  radar = log.RadarState.new_message(mdMonoTime=NOW)
  radar.leadsLeft = [dict(status=True, radar=True, dRel=-11, yRel=3)]
  slots = scene_slots(None, None, None, radar, NOW, rear_zones=('L',))
  assert slots['LR'][0] == 11  # a measured vehicle comes first


class Queue:
  """Standing or driving in a queue: a picture every 1.3 s, the radar of the vehicle ahead all the time."""
  def __init__(self, speed=0.):
    self.memory, self.now, self.scene, self.speed = SceneMemory(), NOW, None, speed
    self.car = SimpleNamespace(vEgo=speed, steeringAngleDeg=0., gearShifter='drive')

  def picture(self, *objects, lenses=('road', 'wide')):
    self.scene = log.Event.new_message(logMonoTime=self.now - 400_000_000, valid=True)
    scene = self.scene.init('drivingSceneObjects')
    scene.exposureBootNanos, scene.lenses = BOOT, list(lenses)
    scene.objects = [dict(kind=kind, forward=d, right=y) for kind, d, y in objects]

  def run(self, seconds, lead=5.):
    shown = []
    for _ in range(round(seconds * 20)):
      self.now += 50_000_000
      radar = log.RadarState.new_message(mdMonoTime=self.now)
      radar.leadOne = dict(status=True, radar=True, dRel=lead, yRel=0., vLead=self.speed)
      slots = scene_slots(self.scene, None, None, radar, self.now, remembered=self.memory.update(self.scene, self.car, self.now))
      shown.append(self.memory.steady.update(slots, self.now))
    return shown


def test_icons_stay_between_two_pictures():
  queue, objects = Queue(), (('car', 6.9, 0.), ('truck', 5., -3.), ('motorcycle', 5.5, 3.))
  shown = []
  for _ in range(6):
    queue.picture(*objects)
    shown += queue.run(1.3)
  for side, kind in (('FF', 'car'), ('LF', 'truck'), ('RF', 'motorcycle')):
    assert {slots[side][2] for slots in shown} == {kind}
  assert all(slots['FF'][0] == 5. for slots in shown)  # where the radar measures it


def test_what_is_gone_goes_and_nothing_stays_for_ever():
  queue = Queue()
  for _ in range(3):
    queue.picture(('car', 6.9, 0.), ('person', 5., -2.5))
    queue.run(1.3)
  queue.picture(('car', 6.9, 0.))
  queue.run(1.3)
  queue.picture(('car', 6.9, 0.))
  assert all('LF' not in slots for slots in queue.run(1.3)[16:])
  queue = Queue()
  queue.picture(('truck', 5., -3.))
  assert 'LF' in queue.run(2.)[-1] and 'LF' not in queue.run(3.)[-1]  # no pictures any more


def test_it_falls_back_as_we_pass_it():
  queue = Queue(speed=5.)
  queue.picture(('person', 9., 3.))
  places = [slots['RF'][0] for slots in queue.run(1.) if 'RF' in slots]
  assert len(places) > 5 and places[0] - places[-1] > 1.


def test_an_error_in_the_display_never_reaches_the_control_loop():
  memory = SceneMemory()
  assert memory.update(None, SimpleNamespace(), NOW) is None and memory.update(None, Queue().car, NOW) is None


def test_the_radar_tells_where_and_each_target_counts_once():
  rows = [('car', 8., .1), ('motorcycle', 7., .9), ('person', 7.5, .2)]
  assert _snap(rows, [(7.8, 0.)]) == [('car', 7.8, 0., True), ('motorcycle', 7., .9, False), ('person', 7.5, .2, False)]


def test_an_icon_does_not_change_for_a_moment():
  steady, t = SteadySlots(), NOW
  car, moto = (6., 0., 'car'), (5.5, .5, 'motorcycle')
  assert steady.update({'FF': car}, t)['FF'] == car
  assert steady.update({}, t + 300_000_000)['FF'] == car and steady.update({'FF': (6.5, 0., 'box')}, t + 400_000_000)['FF'] == (6.5, 0., 'car')
  assert 'FF' not in steady.update({'LF': (6.2, 2., 'car')}, t + 450_000_000)  # it moved over
  steady.update({'FF': car}, t + 500_000_000)
  kinds = [steady.update({'FF': moto}, t + 500_000_000 + i * 50_000_000)['FF'][2] for i in range(1, 14)]
  assert kinds[:9] == ['car'] * 9 and kinds[-1] == 'motorcycle'
  assert steady.update({}, t + 5_000_000_000) == {}
