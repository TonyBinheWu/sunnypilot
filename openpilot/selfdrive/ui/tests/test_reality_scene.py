from types import SimpleNamespace as Obj
import math

import pytest
import pyray as rl

from openpilot.selfdrive.ui.layout_profile import defaults
from openpilot.selfdrive.controls.radar_constants import RADAR_TO_CAMERA
from openpilot.selfdrive.ui.onroad.reality_scene import RealityScene, ego_lamps, fresh, vehicle_points


def test_scene_uses_only_supported_observations():
  line = Obj(x=[2, 10, 20], y=[0, 0, 1])
  model = Obj(position=line, laneLines=[line], laneLineProbs=[0.1], leadsV3=[Obj(prob=0.9, x=[10], y=[2])])
  fused = Obj(status=True, dRel=10, yRel=-2)
  errors = Obj(canError=False, radarFault=False, wrongConfig=False, radarUnavailableTemporary=False)
  radar = Obj(leadOne=fused, leadTwo=fused, leadsCenter=[], leadsLeft=[], leadsRight=[], radarErrors=errors)
  assert vehicle_points(model, radar) == [(10, 2)]
  fused.radarTrackId = 7
  assert not vehicle_points(None, radar, standing={7}) and vehicle_points(None, radar, standing={8}) == [(10, 2)]
  errors.radarFault = True
  assert not vehicle_points(None, radar)
  for profile in defaults()["devices"].values():
    scene = RealityScene(profile)
    rect = rl.Rectangle(0, 0, 536, 240)
    assert not scene.geometry(rect, None, None)
    low = scene.geometry(rect, model, None)
    model.laneLineProbs = [0.9]
    assert len(scene.geometry(rect, model, None)) > len(low)
    model.laneLineProbs = [0.1]


def test_session_and_timestamp_gate():
  sm = Obj(valid={"modelV2": True}, recv_frame={"modelV2": 4}, logMonoTime={"modelV2": 1_000_000_000})
  state = Obj(sm=sm, started_frame=3)
  assert fresh(state, "modelV2", 0.5, 1.1)
  assert not fresh(state, "modelV2", 0.5, 1.5)
  assert not fresh(state, "modelV2", 0.5, 0.9)
  state.started_frame = 5
  assert not fresh(state, "modelV2", 0.5, 1.1)

def test_ego_lamps_follow_reported_phase_and_only_color_the_ego():
  from opendbc.car import structs

  car = structs.CarState(canValid=True, brakeLampState="on", turnLampPhaseValid=True, leftBlinker=True, rightBlinker=True)
  for state, expected in (("dark", (True, False, False)), ("left", (True, True, False)),
                          ("right", (True, False, True)), ("both", (True, True, True)), ("unknown", (True, False, False))):
    car.turnLampState = state
    assert ego_lamps(car) == expected
  car.turnLampState = "both"
  car.turnLampPhaseValid = False
  assert ego_lamps(car) == (True, False, False)
  car.turnLampPhaseValid = True
  car.brakeLights = car.brakePressed = True
  for state in ("off", "unknown"):
    car.brakeLampState = state
    assert ego_lamps(car) == (False, True, True)
  car.canTimeout = True
  assert ego_lamps(car) == (False, False, False)
  car.canTimeout = False
  car.canValid = False
  assert ego_lamps(car) == ego_lamps(None) == (False, False, False)
  for profile in defaults()["devices"].values():
    scene = RealityScene(profile)
    rect = rl.Rectangle(0, 0, 536, 240)
    base = scene.geometry(rect, None, None, True)
    lit = scene.geometry(rect, None, None, True, (True, True, True))
    assert len(lit) == len(base) + 7
    assert not scene.geometry(rect, None, None, False, (True, True, True))


@pytest.mark.parametrize("device,w,h", [("c3x", 1600, 1000), ("c4", 476, 240)])
@pytest.mark.parametrize("art", [None, 0, 1, 2, 3, 4])
def test_native_mirrors_flash_with_the_same_side_and_all_brake_lamps_are_independent(device, w, h, art):
  from openpilot.selfdrive.ui.onroad.reality_scene import VehicleStamp

  scene = RealityScene(defaults()["devices"][device])
  if art is not None:
    scene.vehicle_texture, scene.ego_art = Obj(id=1), art
  rect = rl.Rectangle(9, 11, w, h)

  def lamps(brake, left, right):
    faces = scene.geometry(rect, None, None, car_ok=True, lamps=(brake, left, right))
    by_color = {"red": [], "amber": []}
    for item in faces:
      if isinstance(item, VehicleStamp):
        continue
      points, color = item
      rgb = (color.r, color.g, color.b)
      if rgb in ((255, 52, 52), (255, 176, 32)):
        by_color["red" if rgb[1] == 52 else "amber"].append((sum(p.x for p in points)/4, sum(p.y for p in points)/4))
    return by_color["red"], by_color["amber"]

  dark, left = lamps(False, True, False)
  _, right = lamps(False, False, True)
  brakes, hazards = lamps(True, True, True)
  assert not dark and lamps(False, False, False) == ([], [])
  assert len(left) == len(right) == 2 and max(x for x, _ in left) < min(x for x, _ in right)
  assert max(y for _, y in left) - min(y for _, y in left) > 1
  assert sorted(y for _, y in left) == pytest.approx(sorted(y for _, y in right))
  assert sorted(hazards) == sorted(left + right)
  assert len(brakes) == 3 and (brakes, []) == lamps(True, False, False)


def test_ego_flash_edges_refresh_without_a_new_driving_model_frame(monkeypatch):
  from openpilot.selfdrive.ui.onroad import reality_scene

  class Messages(dict):
    valid = {"carState": True}
    recv_frame = {"carState": 1}
    logMonoTime = {"carState": 10_000_000_000}

  car = Obj(canValid=True, canTimeout=False, vEgo=0., steeringAngleDeg=0., brakeLampState="on", turnLampPhaseValid=True, turnLampState="both",
            leftBlindspot=False, rightBlindspot=False)
  state = Obj(sm=Messages(carState=car), started_frame=1, device_scene_eco=True)
  scene = RealityScene(defaults()["devices"]["c4"])
  scene.vehicle_texture = Obj(id=1)
  scene.next_objects = scene.next_style_check = math.inf
  now = [10.]
  monkeypatch.setattr(reality_scene.time, "monotonic", lambda: now[0])
  for draw in ("draw_rectangle_gradient_v", "draw_texture_pro"):
    monkeypatch.setattr(rl, draw, lambda *args: None)
  monkeypatch.setattr(reality_scene.scene_ground.Glow, "draw", lambda *args: None)
  submitted = []
  def record_fan(points, count, color):
    assert rl.ffi.typeof(points) == rl.ffi.typeof("Vector2 *")
    submitted.append((int(rl.ffi.cast("uintptr_t", points)), count))
  monkeypatch.setattr(rl, "draw_triangle_fan", record_fan)
  rect = rl.Rectangle(0, 0, 476, 240)
  scene.draw(rect, state)
  assert len(scene.faces) == 8  # ego, three brake lights and four amber repeaters
  # A redraw submits the cached, tightly packed float32 vertices without copying.
  addresses = [(int(rl.ffi.cast("uintptr_t", vertices)), len(vertices)) for vertices, _ in scene.faces[1:]]
  assert submitted == addresses
  submitted.clear()
  scene.draw(rect, state)
  assert submitted == addresses
  now[0] += .006
  car.turnLampState = "dark"
  state.sm.recv_frame["carState"] += 1
  state.sm.logMonoTime["carState"] = int(now[0] * 1e9)
  scene.draw(rect, state)
  assert len(scene.faces) == 4 and len(scene.accents) == 1  # the light of the brake lamps on the road
  now[0] += .51
  scene.draw(rect, state)
  assert not scene.faces and not scene.accents


def test_chase_uses_signed_rear_positions_and_suppresses_duplicates():
  from opendbc.car import structs
  from openpilot.selfdrive.ui.onroad.reality_scene import rear_points

  car = structs.CarState(canValid=True, displayRearLeftDistance=9, displayRearLeftLateral=3)
  lead = Obj(status=True, radar=True, dRel=-9.5, yRel=3)
  center = Obj(status=True, radar=True, dRel=-12, yRel=0)
  errors = Obj(canError=False, radarFault=False, wrongConfig=False, radarUnavailableTemporary=False)
  radar = Obj(leadOne=lead, leadTwo=center, leadsLeft=[lead], leadsRight=[], leadsCenter=[], radarErrors=errors)
  assert rear_points(car, radar) == ((-9, -3), (-12, 0))
  errors.canError = True
  assert rear_points(car, radar) == ((-9, -3),)
  car.canValid = False
  assert not rear_points(car, radar)


@pytest.mark.parametrize('device,width,height', [('c4', 476, 240), ('c3x', 1248, 1000)])
def test_follow_to_stop_keeps_one_visible_front_icon_through_sensor_handoff(device, width, height):
  from openpilot.cereal import log
  from openpilot.selfdrive.ui.onroad.reality_scene import VehicleStamp

  scene = RealityScene(defaults()['devices'][device])
  scene.vehicle_texture, scene.ego_art = Obj(id=1), 1
  rect = rl.Rectangle(0, 0, width, height)
  radar, model = log.RadarState.new_message(), log.ModelDataV2.new_message()
  radar.leadOne.status = True
  radar.leadOne.dRel = 3.4
  model.leadsV3 = [dict(prob=.95, x=[3.4 + RADAR_TO_CAMERA], y=[0.])]
  projections = []
  for camera, fused in ((model, radar), (model, None), (None, radar)):
    faces = scene.geometry(rect, camera, fused, car_ok=True, lamps=(True, False, False))
    # The close lead stands ahead of our car and is seen over its roof, with brake lamps still independently visible.
    assert isinstance(faces[-4], VehicleStamp)
    assert sum(color.r == 0xCE for _, color in faces[:-4]) == 1  # one roof
    assert min(p.y for vertices, _ in faces[:-4] for p in vertices) < faces[-4].destination.y - 5
    assert all((color.r, color.g, color.b) == (255, 52, 52) for _, color in faces[-3:])
    projections.append([axis for vertices, _ in faces[:-4] for p in vertices for axis in (p.x, p.y)])
  assert projections[1] == pytest.approx(projections[0], abs=1e-4)
  assert projections[2] == pytest.approx(projections[0], abs=1e-4)

  # A fresh camera classification must not add a second vehicle.
  typed = scene.geometry(rect, model, radar, True, objects=[('car', 3.4 + RADAR_TO_CAMERA, 0., None)])
  assert isinstance(typed[-1], VehicleStamp)
  assert [axis for vertices, _ in typed[:-1] for p in vertices for axis in (p.x, p.y)] == pytest.approx(projections[0], abs=1e-4)
  # The real lead pulling away updates immediately. Missing observations clear it.
  radar.leadOne.dRel = 28.
  far = scene.geometry(rect, None, radar, True)
  assert isinstance(far[-1], VehicleStamp)
  assert max(p.y for p in far[0][0]) < max(projections[0][1::2])
  radar.leadOne.status = False
  assert len(scene.geometry(rect, None, radar, True)) == 1


def test_chase_camera_does_not_pump_or_retain_targets_on_intermittent_rear_scans():
  from openpilot.selfdrive.ui.onroad.reality_scene import ChaseFraming

  camera = ChaseFraming()
  rear = ((-8., -3.),)
  def update(frame, targets, session=1):
    return camera.update(session, targets, frame / 20)

  assert all(update(i, rear if i % 2 else ()) == 0 for i in range(20))
  widened = [update(i, rear) for i in range(20, 71)]
  assert widened[-1] == 18 and all(0 <= b-a <= .501 for a, b in zip(widened, widened[1:]))
  for i in range(71, 171):
    assert update(i, rear if i % 2 else ()) == widened[-1]
  # Framing can outlive a sensor return; the return itself is never cached.
  scene = RealityScene(defaults()['devices']['c4'])
  rect = rl.Rectangle(0, 0, 476, 240)
  assert scene.geometry(rect, None, None, rear=rear, setback=widened[-1])
  assert not scene.geometry(rect, None, None, rear=(), setback=widened[-1])
  assert update(172, (), session=2) == 0
  assert update(173, rear, session=2) == 0
  assert update(500, rear, session=2) == 0


def test_live_view_holds_lead_position_when_rear_radar_drops_out(monkeypatch):
  from opendbc.car import structs
  from openpilot.cereal import log
  from openpilot.selfdrive.ui.onroad import reality_scene

  class Messages(dict):
    pass

  car = structs.CarState(canValid=True, standstill=True)
  radar = log.RadarState.new_message()
  radar.leadOne.status, radar.leadOne.dRel = True, 4.
  sm = Messages(carState=car, radarState=radar)
  sm.valid = dict.fromkeys(sm, True)
  sm.recv_frame, sm.logMonoTime = {}, {}
  state = Obj(sm=sm, started_frame=1)
  scene = RealityScene(defaults()['devices']['c4'])
  scene.next_objects = scene.next_style_check = math.inf
  scene.vehicle_texture = Obj(id=1)
  monkeypatch.setattr(scene, 'draw_map', lambda *_: None)
  for op in ('draw_rectangle_gradient_v', 'draw_texture_pro', 'draw_triangle_strip', 'draw_triangle_fan'):
    monkeypatch.setattr(rl, op, lambda *_: None)

  def frame(i, rear):
    now = i * .05
    car.displayRearLeftDistance, car.displayRearLeftLateral = (8., 3.) if rear else (0., 0.)
    for key in sm:
      sm.recv_frame[key], sm.logMonoTime[key] = i, round(now * 1e9)
    monkeypatch.setattr(reality_scene.time, 'monotonic', lambda: now)
    scene.draw(rl.Rectangle(0, 0, 476, 240), state)
    # The front return sits to the right of this independently measured left rear.
    boxes = [vertices for item in scene.faces if not isinstance(item, reality_scene.VehicleStamp)
             for vertices, color in (item,) if color.r == 0xCE]
    centers = [sum(p.x for p in vertices) / len(vertices) for vertices in boxes]
    return boxes[centers.index(max(centers))][0].y if centers else None

  initial = frame(1, False)
  assert initial is not None
  assert all(frame(i, i % 2 == 0) == initial for i in range(2, 22))
  for i in range(22, 90):
    widened = frame(i, True)
  assert widened is not None and widened != initial
  assert all(frame(i, i % 2 == 0) == widened for i in range(90, 110))
  radar.leadOne.status = False
  assert frame(111, False) is None


@pytest.mark.parametrize('device,width,height', [('c4', 476, 240), ('c3x', 1600, 1000)])
def test_radar_vehicle_models_preserve_measured_position_and_depth_order(device, width, height):
  from openpilot.selfdrive.ui.onroad.reality_scene import VehicleStamp, rear_points, rear_setback

  scene = RealityScene(defaults()['devices'][device])
  scene.vehicle_texture = Obj(id=1)
  rect = rl.Rectangle(11, 17, width, height)
  car = Obj(canValid=True, leftBlindspot=True, rightBlindspot=True,
            displayRearLeftDistance=4.0, displayRearLeftLateral=3.2,
            displayRearRightDistance=4.0, displayRearRightLateral=3.2)
  rear = rear_points(car, None)
  assert rear == ((-4.0, -3.2), (-4.0, 3.2))
  scene.corners = ((1.2, -1.35), (32, 3.2))
  faces = scene.geometry(rect, None, None, car_ok=True, rear=rear)
  stamps = [i for i, item in enumerate(faces) if isinstance(item, VehicleStamp)]
  assert len(stamps) == 1
  roofs = [(i, vertices) for i, item in enumerate(faces) if not isinstance(item, VehicleStamp)
           for vertices, color in (item,) if color.r == 0xCE]
  assert len(roofs) == 4
  for (index, vertices), (z, x) in zip(roofs, sorted((*scene.corners, *rear), key=lambda p: -p[0]), strict=True):
    drawn = scene.placed(z, 'car')
    assert (index < stamps[0]) == (drawn > 1.3)
    depth = drawn + 8 + rear_setback([(scene.placed(d, 'car') - RADAR_TO_CAMERA, y) for d, y in rear])
    center_x = rect.x + width * (435 + x * 740 / depth) / 1000
    assert min(p.x for p in vertices) < center_x < max(p.x for p in vertices)
    assert all(math.isfinite(p.y) for p in vertices)


def test_blindspot_flags_and_invalid_ranges_do_not_create_ground_returns():
  from openpilot.selfdrive.ui.onroad.reality_scene import rear_points

  car = Obj(canValid=True, leftBlindspot=True, rightBlindspot=True)
  assert not rear_points(car, None)
  car.displayRearLeftDistance, car.displayRearLeftLateral = 3, float('nan')
  car.displayRearRightDistance, car.displayRearRightLateral = float('inf'), 1
  assert not rear_points(car, None, ((-3, float("nan")), (-61, 2), (-3, 14)))


@pytest.mark.parametrize('left,right', [(False, False), (True, False), (False, True), (True, True)])
@pytest.mark.parametrize('corners', [(), ('left',), ('right',), ('left', 'right')])
def test_native_distinguishes_side_only_returns_and_blindspot_warnings(monkeypatch, left, right, corners):
  from openpilot.selfdrive.ui.onroad import reality_scene, scene_hud

  class Messages(dict):
    valid = {'carState': True, 'liveTracks': True}
    recv_frame = {'carState': 1, 'liveTracks': 1}
    logMonoTime = {'carState': 1_000_000_000, 'liveTracks': 1_000_000_000}

  car = Obj(canValid=True, canTimeout=False, vEgo=0., steeringAngleDeg=0., brakeLights=False, turnLampState='dark', leftBlindspot=left, rightBlindspot=right)
  errors = Obj(canError=False, wrongConfig=False, radarFault=False, radarUnavailableTemporary=False)
  points = [Obj(radarSource='corner180' if side == 'left' else 'corner235', trackId=1, vLead=0., measured=True, dRel=.1,
                yRel=3 if side == 'left' else -3) for side in corners]
  tracks = Obj(errors=errors, hasDisplayData=False, points=points, cornerScanMonoTime=1_000_000_000)
  state = Obj(sm=Messages(carState=car, liveTracks=tracks), started_frame=1)
  scene = RealityScene(defaults()['devices']['c4'])
  scene.vehicle_texture = Obj(id=1)
  scene.next_objects = scene.next_style_check = float('inf')
  now = [1.2]
  monkeypatch.setattr(reality_scene.time, 'monotonic', lambda: now[0])
  monkeypatch.setattr(scene, 'draw_map', lambda *_: None)
  monkeypatch.setattr(rl, 'draw_rectangle_gradient_v', lambda *_: None)
  monkeypatch.setattr(rl, 'draw_texture_pro', lambda *_: None)
  bars = []
  rings = []
  monkeypatch.setattr(rl, 'draw_ring', lambda center, *_: rings.append(center.x))
  monkeypatch.setattr(rl, 'draw_rectangle_rec', lambda rect, _color: bars.append((rect.x, rect.height)))
  rect = rl.Rectangle(0, 0, 476, 240)
  scene.draw(rect, state)
  assert len(scene.faces) == 1 and isinstance(scene.faces[0], reality_scene.VehicleStamp)
  assert not bars
  scene_hud.blind_spots(rect, 1., rl.RED if left else None, rl.RED if right else None)
  assert bars == [(x, rect.height) for active, x in ((left, 0), (right, rect.width - 13)) if active]  # the whole edge
  assert rings == pytest.approx([rect.width * (.055 if side == 'left' else .945) for side in corners for _ in range(2)])
  now[0] = 1.4  # The radar packet expires while carState is still fresh.
  rings.clear()
  scene.draw(rect, state)
  assert not rings and not scene.corners and scene.corner_sides == (False, False)


def test_corner_clipping_preserves_real_ranges_and_requires_a_fresh_scan():
  from openpilot.selfdrive.ui.driving_intent import corner_observations
  from openpilot.cereal import car

  now = 10.
  data = car.RadarData.new_message(cornerScanMonoTime=int(now * 1e9), hasDisplayData=True)
  data.displayPoints = [dict(radarSource=source, dRel=d, yRel=y, measured=measured) for source, d, y, measured in (
    ('corner180', 0., 3., True), ('corner235', .2, -3., True), ('corner235', .201, -4., True),
    ('corner430', .2, 2., True), ('corner235', -5., 4., True), ('frontRadar', 0., 5., True))]
  points, sides = corner_observations(data, now)
  assert sides == (True, True) and len(points) == 3
  assert points[0] == pytest.approx((.201, 4.)) and points[1] == pytest.approx((.2, -2.)) and points[2] == (-5., -4.)
  assert corner_observations(data, now + .5) == ((points[1],), (False, False))
  data.cornerScanMonoTime = 0
  assert corner_observations(data, now)[1] == (False, False)
  data.errors.radarFault = True
  assert corner_observations(data, now) == ((), (False, False))


def test_near_plane_clips_vehicle_faces_before_projection():
  scene = RealityScene(defaults()['devices']['c4'])
  rect = rl.Rectangle(0, 0, 476, 240)
  assert not scene.geometry(rect, None, None, objects=[('car', -20, 0, None)])
  assert not scene.geometry(rect, None, None, objects=[('car', float('nan'), 0, None)])
  # This footprint straddles the near plane. Keep the visible part without
  # dividing by depths behind the camera or returning inverted coordinates.
  faces = scene.geometry(rect, None, None, objects=[('car', -7, 1.5, None)])
  assert faces and all(3 <= len(corners) for corners, _ in faces)
  assert all(math.isfinite(p.x) and math.isfinite(p.y) for corners, _ in faces for p in corners)


def test_model_only_geometry_draws_observed_surface_and_separate_classes():
  line = lambda y: Obj(x=[4, 10, 20], y=[y] * 3)
  model = Obj(position=line(0), laneLines=[], laneLineProbs=[], leadsV3=[],
              roadEdges=[line(-4), line(4)], roadEdgeStds=[.1, .2])
  for profile in defaults()['devices'].values():
    scene = RealityScene(profile)
    rect = rl.Rectangle(0, 0, 536, 240)
    bare = scene.geometry(rect, model, None, model_only=True)
    objects = [('person', 8., -2.), ('motorcycle', 12., 1.)]
    assert len(scene.geometry(rect, model, None, objects=objects, model_only=True)) == len(bare) + 5
    model.roadEdgeStds[0] = .8
    assert len(scene.geometry(rect, model, None, model_only=True)) < len(bare)
    model.roadEdgeStds[0] = .1


def test_possible_junction_requires_two_measured_openings_and_narrowing():
  from openpilot.selfdrive.ui.onroad.reality_scene import road_opening
  x = list(range(0, 60, 2))
  center = [n * .05 for n in x]
  spread = [3. if 18 <= n < 30 else 0. for n in x]
  edges = [Obj(x=x, y=[y + sign * (4 + w) for y, w in zip(center, spread)]) for sign in (-1, 1)]
  model = Obj(position=Obj(x=x, y=center), roadEdges=edges, roadEdgeStds=[.2, .2])
  assert road_opening(model) == (18., 30.)
  model.roadEdgeStds[0] = .8
  assert road_opening(model) is None
  model.roadEdgeStds[0] = .2
  model.roadEdges[1] = Obj(x=x, y=[y + 4 for y in center])
  assert road_opening(model) is None


def test_directional_meshes_and_crossroad_project_on_both_displays():
  import math
  for profile in defaults()['devices'].values():
    scene = RealityScene(profile)
    rect = rl.Rectangle(0,0,540,360)
    scene.junction = [[(0,0),(0,24)], [(0,24),(18,24)], [(0,24),(-18,24)], [(0,24),(0,48)]]
    def vertices(heading):
      faces = scene.geometry(rect,None,None,objects=[('car',21,2,heading)],model_only=True)
      return tuple((v.x,v.y) for v in faces[-1][0])
    assert len({vertices(h) for h in (0,math.pi,math.pi/2,-math.pi/2)}) == 4
    assert len(scene.geometry(rect,None,None,model_only=True)) == 4


def test_dynamic_scene_crossing_traffic_unknown_leads_and_elevated_occupancy():
  import math
  from openpilot.selfdrive.ui.onroad.reality_scene import VehicleStamp

  for profile in defaults()['devices'].values():
    scene = RealityScene(profile)
    scene.vehicle_texture = Obj(id=1)
    rect = rl.Rectangle(0, 0, 536, 240)
    ego = scene.geometry(rect, None, None, car_ok=True)
    assert len(ego) == 1 and isinstance(ego[0], VehicleStamp)
    # A measured point with no class/heading must not acquire the ego's rear-facing stamp.
    scene.corners = ((20.0, 0.0),)
    plain = scene.geometry(rect, None, None, car_ok=True)
    assert sum(isinstance(f, VehicleStamp) for f in plain) == 1
    assert sum(c.r == 0xCE for _, c in plain[:-1]) == 1

    # The camera classification subsumes the co-located corner point. Check the
    # projection actually puts the tip of the travel arrow on the side of travel.
    def crossing(heading, scene=scene, rect=rect):
      faces = scene.geometry(rect, None, None, car_ok=True, objects=[('truck', 20.0, 0.0, heading)])
      return faces[:-1]

    for h in (-math.pi / 2, math.pi / 2):
      cue = crossing(h)
      arrow = cue[-1][0]
      xs = sorted(v.x for v in arrow)
      center = rect.width * (0.435 + profile['vehicle_x'] / 100)
      assert (xs[-1] - center > center - xs[0]) == (h > 0)
      scene.corners = ()
      assert len(crossing(h)) == len(cue)
    unknown = crossing(None)
    assert len(unknown) == len(cue) - 2  # body without a motion arrow
    scene.cells = ((20.0, 2.0, 1.0),)
    low = scene.geometry(rect, None, None)
    scene.cells = ((20.0, 2.0, 2.0),)
    high = scene.geometry(rect, None, None)
    assert len(low) == len(high) == 2
    assert max(v.y for v in high[0][0]) < max(v.y for v in low[0][0])


def test_native_dynamic_mode_reads_observations_and_clears_stale_packet(monkeypatch):
  import sys
  from openpilot.selfdrive.ui.onroad import reality_scene, scene_objects
  from openpilot.selfdrive.ui.onroad.scene_motion import SceneMotion

  now = [10.0]
  tracker = SceneMotion()
  for i in range(6):
    row = tracker.update([('car', 20.0, -2 + i * 0.7)], 9 + i * 0.2, (0, 0))[0]
  assert row[3] is not None
  monkeypatch.setattr(scene_objects, 'read_scene', lambda stamp, **_: ((row,), (), (), (), stamp, ('road',)) if stamp < 10.5 else ((), (), (), (), None, ()))
  from openpilot.selfdrive.ui.onroad.scene_depth import Surface
  occupancy = Obj(read_surface=lambda stamp: Surface(cells=((21., -3., 1.),), expires=10.5) if stamp < 10.5 else Surface())
  monkeypatch.setitem(sys.modules, 'openpilot.selfdrive.ui.onroad.scene_occupancy', occupancy)
  monkeypatch.setattr(reality_scene.time, 'monotonic', lambda: now[0])
  monkeypatch.setitem(sys.modules, 'openpilot.system.ui.lib.text_measure', Obj(measure_text_cached=lambda *args: Obj(x=16)))
  for fn in ('draw_rectangle_gradient_v', 'draw_triangle_strip', 'draw_triangle_fan', 'draw_rectangle', 'draw_text_ex'):
    monkeypatch.setattr(rl, fn, lambda *args: None)
  scene = RealityScene(next(iter(defaults()['devices'].values())), font=object())
  scene.vehicle_texture = Obj(id=0)
  state = Obj(sm=Obj(valid={}, recv_frame={}), started_frame=1)
  rect = rl.Rectangle(0, 0, 536, 240)
  scene.draw(rect, state, model_only=False)
  assert scene.objects == (row,) and scene.cells == ((21.0, -3.0, 1.0),) and len(scene.faces) > 4
  now[0] += 0.8
  scene.draw(rect, state, model_only=False)
  assert not scene.faces and not scene.objects and not scene.cells

def test_motorcycle_with_unresolved_motion_has_two_wheels_without_a_direction():
  from openpilot.selfdrive.ui.onroad.reality_scene import draw_detected
  faces = []
  draw_detected(lambda _, points, color: faces.append(points), 'motorcycle', 12., 0., None, 1., -8.)
  assert [len(face) for face in faces] == [8, 8, 4]
  assert all(z == 12. for points in faces for _, z, _ in points)


def test_crossing_motorcycle_wheels_and_arrow_follow_observed_motion():
  import math
  from openpilot.selfdrive.ui.onroad.reality_scene import draw_detected

  for sign in (-1, 1):
    faces = []
    draw_detected(lambda _, points, color: faces.append((points, (color.r, color.g, color.b))),
                  'motorcycle', 12., 0., sign * math.pi / 2, 1., -8.)
    tires = [points for points, rgb in faces if rgb == (0x34, 0x46, 0x51)]
    assert len(tires) == 2
    axles = [sum(x for x, _, _ in tire) / len(tire) for tire in tires]
    assert sign * (axles[1] - axles[0]) > 1.
    arrow = faces[-1][0]
    assert sign * (arrow[-1][0] - arrow[0][0]) > 0


def test_c4_split_map_rejects_previous_route_and_expired_images(monkeypatch):
  import numpy as np

  class Messages(dict):
    valid = {"navRoute": True, "navInstructionCarrot": True}
    recv_frame = dict.fromkeys(valid, 4)
    logMonoTime = dict.fromkeys(valid, 9_900_000_000)

  sm = Messages(navRoute=Obj(carrotRouteId=9_000_000_000, coordinates=[0, 1]))
  state = Obj(sm=sm, started_frame=3)
  scene = RealityScene(defaults()["devices"]["c4"])
  scene.next_demand = 20
  scene.texture = Obj(id=1)
  image = np.zeros((256, 256), dtype=np.uint8)
  image[4, 4] = 128
  scene.map_input = Obj(receive=lambda now: None, image=image, image_time=9.95, route_time=9_000_000_000)
  uploads = []
  monkeypatch.setattr(rl, "update_texture", lambda texture, data: uploads.append(bytes(rl.ffi.buffer(data, 256 * 256 * 4))))
  assert scene.update_map(state, 10., split=True)
  assert scene.update_map(state, 10.1, split=True)
  assert len(uploads) == 1
  assert uploads[0][:4] == bytes((18, 25, 34, 255))
  offset = (4 * 256 + 4) * 4
  assert uploads[0][offset:offset+4] == bytes((34, 125, 242, 255))
  assert not scene.update_map(state, 11.5, split=True)
  sm["navRoute"].carrotRouteId = 9_950_000_000
  assert not scene.update_map(state, 10., split=True)
  sm.logMonoTime["navInstructionCarrot"] = 10_000_000_000
  assert not scene.update_map(state, 10., split=True)
  scene.map_input.route_time = sm["navRoute"].carrotRouteId
  scene.map_input.image_time = 10.
  assert scene.update_map(state, 10.1, split=True)
  sm["navRoute"].coordinates = []
  assert not scene.update_map(state, 10.1, split=True)


def test_strip_batching_preserves_gaps_winding_and_optional_path_outline():
  from openpilot.selfdrive.ui.onroad.reality_scene import RoadStrip
  line = Obj(x=[0, 5, 10, 15, 20, 25, 21, 22], y=[0, 0, 1, float('nan'), 3, 3, 2, 2])
  model = Obj(position=line, laneLines=[], laneLineProbs=[], roadEdges=[], roadEdgeStds=[], leadsV3=[])
  scene = RealityScene(next(iter(defaults()['devices'].values())))
  rect = rl.Rectangle(0, 0, 536, 240)
  paths = scene.geometry(rect, model, None, model_only=True)
  assert [len(strip.vertices) for strip in paths] == [6, 4, 4]
  for strip in paths:
    assert isinstance(strip, RoadStrip)
    points = strip.vertices
    for i in range(2, len(points)):
      a, b, c = (points[i-2], points[i-1], points[i]) if not i % 2 else (points[i-1], points[i-2], points[i])
      assert (b.x-a.x)*(c.y-a.y) < (b.y-a.y)*(c.x-a.x)
  detailed = scene.geometry(rect, model, None, detailed=True, model_only=True)
  assert len(detailed) == 3 * len(paths)
  for base, left, right in zip(paths, detailed[3:6], detailed[6:], strict=True):
    for i in range(0, len(base.vertices), 2):
      assert base.vertices[i].x <= left.vertices[i].x < right.vertices[i].x <= base.vertices[i+1].x


def test_seven_continuous_model_lines_use_seven_draws():
  def line(offset):
    return Obj(x=[3*i for i in range(33)], y=[offset + i*i/500 for i in range(33)])
  model = Obj(position=line(0), laneLines=[line(i) for i in (-5, -1.7, 1.7, 5)], laneLineProbs=[.9]*4,
              roadEdges=[line(-6), line(6)], roadEdgeStds=[.1, .1], leadsV3=[])
  scene = RealityScene(next(iter(defaults()['devices'].values())))
  from openpilot.selfdrive.ui.onroad.reality_scene import RoadStrip
  strips = [f for f in scene.geometry(rl.Rectangle(0, 0, 536, 240), model, None) if isinstance(f, RoadStrip)]
  assert len(strips) == 6 and len(scene.accents) == 3 and sum(len(s.vertices) for s in strips) == 396


def test_c4_moves_back_for_a_close_follower_and_returns_later():
  from openpilot.selfdrive.ui.onroad.reality_scene import CompactFraming, behind_view
  camera = CompactFraming(1.5)
  def run(start, seconds, rear, session=1):
    for i in range(round(seconds * 20) + 1):
      distance = camera.update(session, rear, start + i * .05)
    return distance
  assert run(0., .5, ((-8., 0.),)) == 1.5  # not for a short return
  assert run(.55, 3., ((-8., 0.),)) == camera.BACK and camera.tilt == 1.
  assert run(3.6, 3., ((-4., 0.),)) == camera.BACK  # closing in does not pump the view
  assert run(6.7, 3., ()) == camera.BACK
  assert run(9.8, 6., ()) == 1.5 and camera.tilt == 0.
  assert run(20., 5., ((-15., 0.),)) == 1.5  # shown in the inset
  run(30., 3., ((-9., 0.),))
  assert camera.update(2, (), 33.1) == 1.5
  scene = RealityScene(defaults()['devices']['c4'], compact_chase=True)
  rect = rl.Rectangle(0, 0, 476, 240)
  scene.tilt = 1.
  near = scene.geometry(rect, None, None, rear=((-8., 0.),), setback=camera.BACK)
  assert near and not scene.geometry(rect, None, None, rear=((-30., 0.),), setback=camera.BACK)
  assert not behind_view(-8., -26.) and behind_view(-24., -26.)
  assert all(0 < p.y < 240 for vertices, _ in near for p in vertices)  # the follower is shown completely


@pytest.mark.parametrize('device', ['c4', 'c3x'])
def test_the_drawn_gap_is_the_measured_one_ahead_and_behind(device):
  from openpilot.selfdrive.ui.onroad.reality_scene import EGO_DRAWN, EGO_Z, TRAFFIC_STYLE
  from openpilot.selfdrive.ui.onroad.scene_spacing import EGO_LENGTH, LENGTH
  scene = RealityScene(defaults()['devices'][device])
  size = scene.style['vehicle_size'] / 100
  for kind in TRAFFIC_STYLE:
    half = TRAFFIC_STYLE[kind][2] * size / 2
    for gap in (0., 1., 4.6, 30.):
      assert scene.placed(gap, kind) - half - (EGO_Z + EGO_DRAWN * size) == pytest.approx(gap)
      assert EGO_Z - (scene.placed(-(EGO_LENGTH + gap + LENGTH[kind] / 2), kind) + half) == pytest.approx(gap)
    way = [scene.placed(d / 10, kind) for d in range(-200, 200)]
    assert all(0 < b - a < .3 for a, b in zip(way, way[1:], strict=False))  # a passing vehicle never jumps
