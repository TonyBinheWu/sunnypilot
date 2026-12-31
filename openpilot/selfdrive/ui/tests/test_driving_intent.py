import math
from types import SimpleNamespace

import pytest

from opendbc.car import structs
from openpilot.cereal import log
from openpilot.selfdrive.car.cruise import V_CRUISE_MAX
from openpilot.selfdrive.carrot.server.features import ws
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper
from openpilot.selfdrive.ui.driving_intent import CornerVehicles, RadarVehicles, corner_observations, corner_points, driving_intent, parking_sectors
from openpilot.selfdrive.ui.scc_lead_monitor import ACCELERATING, LOST, MISMATCH, SccLeadMonitor
from openpilot.selfdrive.ui.onroad import reality_scene


NOW = 100.
STAMP = int(NOW * 1e9)


def test_parking_sectors_require_observations_and_keep_clipped_returns_side_only():
  assert parking_sectors([], (True, False)) == ('left',)
  assert parking_sectors([(-3, 0), (4, 0), (0, -3), (0, 3)], (False, True)) == ('ahead', 'left', 'right', 'rear')
  assert not parking_sectors([(7, 0), (float('nan'), 0), (0, 0)], (False, False))


class Samples(dict):
  def __init__(self):
    super().__init__()
    self.valid, self.seen, self.logMonoTime, self.recv_frame = {}, {}, {}, {}

  def publish(self, name, **fields):
    value = log.Event.new_message().init(name)
    for field, data in fields.items():
      setattr(value, field, data)
    self[name] = value
    self.valid[name] = self.seen[name] = True
    self.logMonoTime[name] = STAMP
    self.recv_frame[name] = 10
    return value

  def update(self, timeout):
    assert timeout == 0


@pytest.fixture
def sm():
  s = Samples()
  s.publish('carState', canValid=True, gearShifter='drive', vEgo=18., vEgoCluster=20., vCruise=110.)
  s.publish('carControl', latActive=True, longActive=True)
  s.publish('selfdriveState')
  s.publish('modelV2')
  s.publish('longitudinalPlan', plannerProfile='sunny', speedConstraint='cruise', aTarget=.3)
  return s


@pytest.fixture
def stock_scene(sm):
  sm['carControl'].longActive = False
  sm['carState'].cruiseState.enabled = True
  sm['carState'].aEgo = .9
  sm['longitudinalPlan'].speedConstraint = 'stockLong'
  md = sm['modelV2']
  md.position.x, md.position.y = [0., 20., 40., 80.], [0., -1., -3.5, -10.]
  md.velocity.x = [18.]
  md.leadsV3 = [{'x': [39.], 'y': [-3.5], 'v': [13.], 'prob': .98}]
  sm.publish('liveTracks', points=[{'radarSource': 'scc', 'measured': True, 'dRel': 37.}])
  monitor = SccLeadMonitor()

  def cue(dt):
    sm.logMonoTime.update(dict.fromkeys(sm, STAMP + round(dt * 1e9)))
    return driving_intent(sm, NOW + dt, scc_monitor=monitor)['reason']
  return cue


def test_camera_lead_on_curve_and_stock_dropout(sm, stock_scene):
  assert stock_scene(0.) == 'Factory cruise control'
  sm['liveTracks'].points = []
  assert stock_scene(.1) == 'Factory cruise control'
  assert stock_scene(.32) == ACCELERATING
  sm['carState'].aEgo = 0.
  assert stock_scene(.4) == MISMATCH
  sm['liveTracks'].points = [{'radarSource': 'scc', 'measured': True, 'dRel': 35.}]
  assert stock_scene(.5) == 'Factory cruise control'
  sm['liveTracks'].points[0].dRel = 75.
  stock_scene(.6)
  assert stock_scene(.85) == MISMATCH
  sm['carState'].brakePressed = True
  assert stock_scene(.9) != MISMATCH


def test_scc_target_lost_does_not_claim_a_visual_detection(sm, stock_scene):
  stock_scene(0.)
  sm['liveTracks'].points = []
  sm['modelV2'].leadsV3[0].prob = .12
  sm['carState'].steeringAngleDeg = -13.
  stock_scene(.3)
  assert stock_scene(.6) == LOST
  sm['carState'].steeringAngleDeg = 0.
  assert stock_scene(.7) == 'Factory cruise control'


@pytest.mark.parametrize('case', ['unknown', 'invalid', 'gas', 'op', 'side', 'alert', 'fault', 'gap', 'brake', 'closer'])
def test_no_false_scc_cue(sm, stock_scene, case):
  if case != 'unknown':
    stock_scene(0.)
  sm['liveTracks'].points = []
  stock_scene(.1)
  if case == 'invalid':
    sm.valid['liveTracks'] = False
  elif case == 'gas':
    sm['carState'].gasPressed = True
  elif case == 'op':
    sm['carControl'].longActive = True
  elif case == 'side':
    sm['modelV2'].leadsV3[0].y = [0.]
  elif case == 'alert':
    sm['selfdriveState'].alertStatus = 'critical'
  elif case == 'fault':
    sm['liveTracks'].errors.canError = True
  elif case == 'brake':
    sm['carState'].brakePressed = True
  elif case == 'closer':
    sm['liveTracks'].points = [{'radarSource': 'scc', 'measured': True, 'dRel': 16.}]
  assert stock_scene(1. if case == 'gap' else .35) not in (MISMATCH, ACCELERATING, LOST)


def test_cockpit_scc_translation_and_reset(stock_scene, sm, monkeypatch):
  state = {'scene_sm': sm}
  def read(dt):
    stock_scene(dt)
    monkeypatch.setattr(ws.time, 'monotonic', lambda: NOW + dt)
    return ws._scene_status(state)['reason']
  read(0.)
  sm['liveTracks'].points = []
  read(.2)
  assert read(.45) == '加速中，注意前車'
  sm['carState'].cruiseState.enabled = False
  assert read(.5) != '加速中，注意前車'


def test_direction_and_maneuver_are_independent(sm):
  nav = sm.publish('navInstructionCarrot', carrotSource='native', carrotSourceMonoTime=STAMP, maneuverType='turn',
                   maneuverModifier='right', maneuverDistance=120., distanceRemaining=950.)
  meta = sm['modelV2'].meta
  def read():
    return driving_intent(sm, NOW)
  assert read()['navigation'] == ('Navigation: turn right', 120)
  assert read()['lane'] == ''
  meta.indicatorPrepareDirection, meta.indicatorPrepareSource = 'left', 'forecast_path'
  assert read()['lane'] == 'Model anticipates a left lane change'
  sm['carState'].steeringPressed = True
  assert read()['lane'] == ''
  sm['carState'].steeringPressed = False
  meta.laneChangeDirection = 'left'
  meta.laneChangeState = 'preLaneChange'
  sm['carState'].rightBlindspot = True
  sd = sm['selfdriveState']
  sd.alertType, sd.alertSize = 'laneChangeBlocked/warning', 'small'
  assert read()['lane'] == 'Preparing to change left'
  sm['carState'].leftBlindspot = True
  assert read()['lane'] == 'Waiting for traffic on the left'
  sd.alertSize, sd.alertType = 'none', ''
  meta.laneChangeDirection, meta.laneChangeTrafficBlocked = 'right', True
  assert read()['lane'] == 'Waiting for traffic on the right'
  for phase in ('laneChangeStarting', 'laneChangeFinishing'):
    meta.laneChangeState = phase
    assert read()['lane'] == 'Changing lane right'
  sm['carControl'].latActive = False
  assert read()['lane'] == ''
  assert read()['navigation'] == ('Navigation: turn right', 120)
  nav.maneuverType = 'fork'
  assert read()['navigation'] == ('Navigation: keep right', 120)
  nav.maneuverType = 'off ramp'
  assert read()['navigation'] == ('Navigation: take right exit', 120)
  nav.maneuverType = 'arrive'
  assert read()['navigation'] == ('Navigation: approaching destination', 120)
  nav.maneuverType = 'notification'
  assert read()['navigation'] is None
  nav.maneuverType = 'turn'
  nav.distanceRemaining = 0
  assert read()['navigation'] is None
  nav.distanceRemaining, nav.carrotSourceMonoTime = 100., STAMP - 2_000_000_000
  assert read()['navigation'] is None
  nav.carrotSourceMonoTime, sd.alertStatus = STAMP, 'critical'
  assert (read()['navigation'], read()['lane'], read()['reason']) == (None, '', '')


def test_formosa_camera_limit_keeps_drivers_setting(sm):
  plan = sm['longitudinalPlan']
  plan.plannerProfile, plan.speedConstraint, plan.cameraLimitKph = 'formosa10', 'speedLimit', 80
  data = driving_intent(sm, NOW)
  assert (data['cruiseKph'], data['limitKph'], data['reason']) == (110., 80, 'Road speed limit')
  plan.plannerProfile = 'sunny'
  assert driving_intent(sm, NOW)['limitKph'] is None


def test_speed_sources_units_ceiling_and_expiry(sm):
  def read():
    return driving_intent(sm, NOW)
  assert (read()['speedKph'], read()['cruiseKph'], read()['limitKph'], read()['reason']) == (
    72., 110., None, 'Accelerating to cruise limit')
  plan = sm['longitudinalPlan']
  for source, expected in (('e2eCurve', 'Model slowing for a curve'), ('visionLead', 'Following a camera lead'),
                           ('signalHold', 'Waiting at signal'), ('future_source', 'Speed reason unavailable')):
    plan.speedConstraint = source
    assert read()['reason'] == expected
  sm['carControl'].longActive = False
  assert read()['reason'] == 'Longitudinal assist inactive'
  sm['carState'].cruiseState.enabled, plan.speedConstraint = True, 'stockLong'
  assert read()['reason'] == 'Factory cruise control'
  sm['carState'].vCruise = 72
  assert read()['reason'] == ''
  sm['carState'].vCruise, sm['carState'].vEgoCluster = 160, 0
  assert read()['cruiseKph'] == V_CRUISE_MAX
  assert read()['speedKph'] == pytest.approx(64.8)
  sm['carState'].vCruise = 255
  assert read()['cruiseKph'] is None
  sm['carState'].canTimeout = True
  assert read()['speedKph'] is None
  sm['carState'].canTimeout = False
  assert driving_intent(sm, NOW, started_frame=11)['speedKph'] is None
  assert driving_intent(sm, NOW + .51)['speedKph'] is None


def test_auto_hold_after_braking_shows_cruise_off_even_without_ceiling(sm, monkeypatch):
  cs, cc, sd = sm['carState'], sm['carControl'], sm['selfdriveState']
  cs.standstill, cs.vEgo, cs.vEgoCluster, cs.vCruise = True, 0., 0., 255.
  cs.brakeHoldActive, cc.longActive = True, False
  assert driving_intent(sm, NOW)['reason'] == 'Auto Hold active · Cruise off'
  monkeypatch.setattr(ws.time, 'monotonic', lambda: NOW)
  assert ws._scene_status({'scene_sm': sm})['reason'] == 'Auto Hold 作用中，巡航未啟用'

  sd.alertType, sd.alertSize = 'brakeHold/noEntry', 'mid'
  assert driving_intent(sm, NOW)['reason'] == ''
  sd.alertSize = 'none'
  cc.longActive = True
  assert driving_intent(sm, NOW)['reason'] == ''
  cc.longActive, cc.enabled = False, True
  assert driving_intent(sm, NOW)['reason'] == ''
  cc.enabled, cs.cruiseState.enabled = False, True
  assert driving_intent(sm, NOW)['reason'] == ''
  cs.cruiseState.enabled, cs.brakeHoldActive = False, False
  assert driving_intent(sm, NOW)['reason'] == ''
  cs.brakeHoldActive = True
  sm.valid['carControl'] = False
  assert driving_intent(sm, NOW)['reason'] == ''


def test_speed_limit_requires_a_current_source(sm):
  native = sm.publish('navInstruction', speedLimit=25.)
  assert driving_intent(sm, NOW)['limitKph'] == 90
  sel = sm.publish('navInstructionCarrot', carrotSource='external', carrotSourceMonoTime=STAMP, speedLimit=30./3.6)
  assert driving_intent(sm, NOW)['limitKph'] is None
  external = sm.publish('carrotNavi', schemaVersion=1, connected=True, sessionId='fixture')
  external.speed.meta.present, external.speed.meta.receivedMonoTimeNanos = True, STAMP
  external.speed.roadLimitValid, external.speed.roadLimitKph = True, 50
  assert driving_intent(sm, NOW)['limitKph'] == 50
  external.speed.meta.receivedMonoTimeNanos = STAMP - 3_000_000_000
  assert driving_intent(sm, NOW)['limitKph'] is None
  sel.carrotSource, sel.speedLimit = 'native', native.speedLimit
  assert driving_intent(sm, NOW)['limitKph'] == 90
  sel.speedLimit = 0
  assert driving_intent(sm, NOW)['limitKph'] is None


def test_lane_wait_only_reports_target_side_observations():
  left = SimpleNamespace(side_object_detected=True, object_detected_count=-2, bsd_hold_counter=0, corner_clear=True, bsd_detected_now=False, coming=None)
  right = SimpleNamespace(side_object_detected=True, object_detected_count=2, bsd_hold_counter=2, corner_clear=True, bsd_detected_now=False, coming=None)
  state = SimpleNamespace(lane_change_state=log.LaneChangeState.preLaneChange,
                          lane_change_direction=log.LaneChangeDirection.left, left=left, right=right, laneChangeBsd=1)
  def wait(radar, car):
    return DesireHelper.waiting_for_side_traffic(state, radar, car)
  assert not wait(True, True)
  left.object_detected_count = 1
  assert wait(True, True) and not wait(False, True)
  state.lane_change_direction = log.LaneChangeDirection.right
  assert wait(False, True) and not wait(False, False)
  state.laneChangeBsd = -1
  assert not wait(False, True)
  state.lane_change_state = log.LaneChangeState.laneChangeStarting
  assert not wait(True, True)


def test_corner_geometry_and_cockpit_use_the_same_observations(sm, monkeypatch):
  def point(source, d, y, measured=True):
    return {'radarSource': source, 'dRel': d, 'yRel': y, 'measured': measured}
  tracks = sm.publish('liveTracks', cornerScanMonoTime=STAMP,
                      points=[point('corner180', 0, 3), point('corner235', -8, -3), point('corner430', 25, 4),
                              point('corner180', 33, 3, False), point('frontRadar', 12, 0), point('corner180', 0, 0)])
  expected = ((-8, 3), (25, -4))
  assert corner_observations(tracks, NOW) == (expected, (True, False))
  assert corner_points(tracks, NOW) == expected
  assert corner_points(tracks, NOW + .6) == ((25, -4),)
  sm['modelV2'].leadsV3 = [{'prob': .9, 'x': [25.5], 'y': [-4.2]}]
  assert len(reality_scene.vehicle_points(sm['modelV2'], None, expected)) == 1
  assert reality_scene.rear_points(sm['carState'], None, expected) == expected[:1]
  monkeypatch.setattr(ws.time, 'monotonic', lambda: NOW)
  state = {'scene_sm': sm}
  assert not ws._scene_status(state)['corners']  # nothing has been seen driving yet
  state['corner_vehicles'].positions = lambda data, _car, now: corner_observations(data, now)[0]
  status = ws._scene_status(state)
  assert status['corners'] == expected and 349 <= status['cornerTtlMs'] <= 350
  assert status['parkingSectors'] == ('left',)
  assert all(len(row) == 4 and row[3].split(':')[0] in ('corner180', 'corner235', 'corner430', 'frontRadar') for row in status['headings'])
  assert status['reason'] == '正加速回到巡航上限'
  assert status['light'] is None  # neither the device's screen nor its camera tells
  tracks.errors.canError = True
  assert not ws._scene_status({'scene_sm': sm})['corners']
  assert not ws._scene_status({'scene_sm': sm})['parkingSectors']
  tracks.errors.canError = False
  tracks.hasDisplayData = True
  assert not corner_points(tracks, NOW)
  tracks.displayPoints = [point('corner430', 24, 3)]
  assert corner_points(tracks, NOW) == ((24, -3),)
  sm['carState'].canTimeout = True
  assert not ws._scene_status({'scene_sm': sm})['corners']


def test_parked_cars_are_not_drawn_but_still_count_as_returns():
  vehicles = CornerVehicles()
  car = SimpleNamespace(vEgo=8., steeringAngleDeg=0.)
  def data(v, **kwargs):
    return structs.RadarData(points=[
      structs.RadarData.RadarPoint(radarSource='corner180', trackId=7, dRel=9., yRel=3., vLead=0., measured=True),
      structs.RadarData.RadarPoint(radarSource='corner180', trackId=8, dRel=12., yRel=-3., vLead=v, measured=True),
      structs.RadarData.RadarPoint(radarSource='corner235', trackId=8, dRel=20., yRel=-3., vLead=math.nan, measured=True)], **kwargs)
  assert vehicles.positions(data(8.), car, NOW) == ((20, 3),)  # a source without a speed cannot be judged
  for i in range(1, 6):
    shown = vehicles.positions(data(8.), car, NOW + .25 * i)
  assert shown == ((12, 3), (20, 3))
  assert vehicles.positions(data(0.), car, NOW + 1.5) == ((12, 3), (20, 3))  # it stops for a moment
  assert len(corner_observations(data(8.), NOW)[0]) == 3
  assert vehicles.positions(data(8., errors={'canError': True}), car, NOW + 1.6) == ()
  assert vehicles.positions(None, None, NOW + 1.7) == ()


def test_poles_seen_by_the_front_radar_are_no_vehicles():
  def lead(track, d, y, v, radar=True):
    return SimpleNamespace(status=True, radar=radar, radarTrackId=track, dRel=d, yRel=y, vLead=v)
  none = SimpleNamespace(status=False, radar=False, radarTrackId=-1, dRel=0., yRel=0., vLead=0.)
  car = SimpleNamespace(vEgo=15., steeringAngleDeg=0.)
  watch = RadarVehicles()
  for i in range(8):
    # 1 pole, 2 moving, 3 the lead that waits, 4 a car that begins to wait, 0 without an identity
    radar = SimpleNamespace(leadOne=lead(3, 40., 0., 0.), leadTwo=none, leadsCenter=[lead(3, 40., 0., 0.)], leadsRight=[lead(1, 20. - i, -5., .3), lead(0, 9., -5., 0.)],
                            leadsLeft=[lead(2, 25., 3.5, 14.), lead(4, 30., 3.5, 10. if i < 6 else 0.)])
    standing = watch.standing(radar, car, NOW + .1 * i)
  assert standing == {1}
  assert watch.standing(radar, None, NOW + 1) == watch.standing(None, car, NOW + 1) == frozenset()


def test_vehicles_behind_reach_60_m_and_other_sources_do_not():
  def shown(track_id):
    data = structs.RadarData(hasDisplayData=True, displayPoints=[
      structs.RadarData.RadarPoint(radarSource='corner430', trackId=track_id, dRel=-55., yRel=3., measured=True)])
    return CornerVehicles().positions(data, SimpleNamespace(vEgo=20., steeringAngleDeg=0.), NOW)
  assert shown(2100) == ((-55, -3),) and shown(2000) == ()


@pytest.mark.parametrize('device,width,height,metric', [('c4', 536, 240, True), ('c3x', 2160, 1080, False)])
def test_native_instruments_draw_separate_readouts_and_cues(sm, monkeypatch, device, width, height, metric):
  sm.publish('navInstructionCarrot', carrotSource='native', carrotSourceMonoTime=STAMP, speedLimit=25.,
             maneuverType='turn', maneuverModifier='right', maneuverDistance=120., distanceRemaining=800.)
  sm['modelV2'].meta.laneChangeDirection, sm['modelV2'].meta.laneChangeState = 'left', 'preLaneChange'
  sm['modelV2'].meta.laneChangeTrafficBlocked = True
  from openpilot.selfdrive.ui.onroad import scene_hud
  shown = {}
  monkeypatch.setattr(reality_scene.time, 'monotonic', lambda: NOW)
  monkeypatch.setattr(scene_hud, 'rl', SimpleNamespace(**{k: getattr(scene_hud.rl, k) for k in ('Rectangle', 'Vector2', 'Color')},
                      **{k: lambda *a: None for k in ('draw_rectangle_rounded', 'draw_rectangle_rec', 'draw_rectangle_gradient_h', 'draw_rectangle_gradient_v',
                                                      'draw_circle_v', 'draw_line_ex', 'draw_ring')}))
  monkeypatch.setattr(scene_hud, 'tr', str)
  monkeypatch.setattr(scene_hud, 'font_fallback', lambda font, text: font)
  monkeypatch.setattr(scene_hud.gui_app, 'font', lambda *_: None)
  monkeypatch.setattr(scene_hud, 'measure_text_cached', lambda font, text, size: SimpleNamespace(x=len(text) * size * .55, y=size))

  def text(value, x, y, size, rgb, *, align=0., maximum=None, **_):
    width = min(len(value) * size * .55, maximum or 1e9)
    shown[value] = (x - width * align, y, width, size)
    return width
  monkeypatch.setattr(scene_hud, 'text', text)
  state = SimpleNamespace(sm=sm, started_frame=1, is_metric=metric)
  rect = reality_scene.rl.Rectangle(0, 0, width, height)

  def draw(**options):
    shown.clear()
    return reality_scene.draw_scene_instruments(rect, state, scene_hud.SceneHud(device == 'c4'), gear='D', gap='2', engaged=True, **options)

  assert draw()
  assert ({'72', '90', '110', 'km/h', 'D'} if metric else {'45', '56', '68', 'mph', 'D'}) <= shown.keys()
  assert 'Waiting for traffic on the left' in shown and 'Turn right' not in shown  # one message only, the most important
  speed, limit, cruise = ('72', '90', '110') if metric else ('45', '56', '68')
  assert shown[speed][3] == max(size for *_, size in shown.values())
  assert shown[limit][0] + shown[limit][2] <= shown[cruise][0]
  assert shown[limit][1] + shown[limit][3] <= shown[speed][1]
  assert all(x >= 0 and y >= 0 and x + w <= width and y + h <= height for x, y, w, h in shown.values())
  assert draw(alert=True) and 'Waiting for traffic on the left' not in shown  # the warning itself is in front
  sm['modelV2'].meta.laneChangeState = 'off'
  assert not draw()
  assert {'Turn right', '120 m' if metric else '394 ft'} <= shown.keys() and 'Accelerating to cruise limit' not in shown


@pytest.mark.parametrize('kind', ['person', 'motorcycle'])
def test_c4_draw_and_cockpit_endpoint_follow_one_radar_id_through_occlusion(sm, monkeypatch, tmp_path, kind):
  import json
  import pyray as rl
  from openpilot.selfdrive.controls.radar_constants import RADAR_TO_CAMERA
  from openpilot.selfdrive.ui.onroad import scene_objects

  clock = [NOW]
  monkeypatch.setattr(ws.time, 'monotonic', lambda: clock[0])
  monkeypatch.setattr(scene_objects, 'camera_clock', lambda: clock[0])
  packet = tmp_path / 'scene.json'
  monkeypatch.setattr(scene_objects, 'PACKET', packet)
  from openpilot.selfdrive.ui.layout_profile import device_layout
  view = reality_scene.RealityScene(device_layout('c4'), compact_chase=True)
  view.vehicle_texture = SimpleNamespace(id=1)
  view.next_style_check = float('inf')
  monkeypatch.setattr(view, 'draw_map', lambda *_: None)
  for fn in ('draw_rectangle_gradient_v','draw_texture_pro','draw_triangle_strip', 'draw_triangle_fan','draw_rectangle_rec'):
    monkeypatch.setattr(rl, fn, lambda *_: None)
  actors = []
  def draw_actor(face, name, z, y, *_, **kwargs):
    actors.append((name, z, y))
  monkeypatch.setattr(reality_scene, 'draw_detected', draw_actor)
  state = SimpleNamespace(sm=sm, started_frame=1)
  server = {'scene_sm': sm}
  for i in range(13):
    clock[0] = NOW + .12*i
    stamp = round(clock[0]*1e9)
    distance = 18.-.12*i
    key = 23 if i < 12 else 24
    visible = i in (0,9)
    packet.write_text(json.dumps({'eof':stamp, 'bootEof':stamp, 'objects':[[kind,distance+RADAR_TO_CAMERA,1.,None]] if visible else []}))
    radar = sm.publish('radarState', leadOne={'status':True,'radar':True,'radarTrackId':key,'dRel':distance,'yRel':-1.})
    sm.publish('liveTracks', points=[{'radarSource':'frontRadar','measured':True,'trackId':key,'dRel':distance,'yRel':-1.,'vRel':-1.}])
    for service in sm:
      sm.logMonoTime[service] = stamp
      sm.recv_frame[service] = 10+i
    actors.clear()
    view.draw(rl.Rectangle(0,0,476,240), state)
    display = ws._scene_status(server)
    assert not display['sceneObjects']
    (actor, depth, lateral), = actors
    assert depth == pytest.approx(view.placed(radar.leadOne.dRel, actor))
    assert lateral == pytest.approx(1.)
    if i < 12:
      row, = display['radarSceneObjects']
      assert row[0] == kind and row[4] == 'frontRadar:23'
      assert actor == kind
      assert row[1] == pytest.approx(radar.leadOne.dRel + RADAR_TO_CAMERA)
    else:
      assert actor == 'car' and not display['radarSceneObjects']
