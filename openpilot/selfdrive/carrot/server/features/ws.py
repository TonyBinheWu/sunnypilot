import json
import time
from functools import cache

from aiohttp import WSMsgType, web

from ...realtime.raw_protocol import build_raw_hello, build_raw_multiplex_hello
from ...realtime.transports import CameraWsHub, RawWsHub


async def ws_raw(request: web.Request) -> web.WebSocketResponse:
  service = (request.match_info.get("service") or "").strip()
  hub: RawWsHub | None = request.app.get("realtime_raw_hub")
  if hub is None:
    raise web.HTTPServiceUnavailable(text="realtime raw hub unavailable")
  if not service or not hub.is_allowed_service(service):
    raise web.HTTPNotFound(text=f"unknown raw service: {service}")

  ws = web.WebSocketResponse(heartbeat=20, max_msg_size=8 * 1024 * 1024, compress=False)
  await ws.prepare(request)
  await ws.send_str(json.dumps(build_raw_hello(service=service), separators=(",", ":")))
  await hub.register(service, ws)
  try:
    async for msg in ws:
      if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.ERROR):
        break
  finally:
    await hub.unregister_client(ws)

  return ws


async def ws_raw_multiplex(request: web.Request) -> web.WebSocketResponse:
  hub: RawWsHub | None = request.app.get("realtime_raw_hub")
  if hub is None:
    raise web.HTTPServiceUnavailable(text="realtime raw hub unavailable")

  services_param = request.query.get("services", "")
  services = [service.strip() for service in services_param.split(",") if service.strip()]
  if not services:
    raise web.HTTPBadRequest(text="missing raw services")
  invalid = [service for service in services if not hub.is_allowed_service(service)]
  if invalid:
    raise web.HTTPNotFound(text=f"unknown raw services: {','.join(invalid)}")

  ws = web.WebSocketResponse(heartbeat=20, max_msg_size=8 * 1024 * 1024, compress=False)
  await ws.prepare(request)
  await ws.send_str(json.dumps(build_raw_multiplex_hello(services=services), separators=(",", ":")))
  await hub.register_many(services, ws)
  try:
    async for msg in ws:
      if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.ERROR):
        break
  finally:
    await hub.unregister_client(ws)

  return ws


async def ws_compact_state(request: web.Request) -> web.WebSocketResponse:
  hub: RawWsHub | None = request.app.get("realtime_raw_hub")
  if hub is None:
    raise web.HTTPServiceUnavailable(text="realtime state hub unavailable")

  services_param = request.query.get("services", "")
  services = [service.strip() for service in services_param.split(",") if service.strip()]
  if not services:
    raise web.HTTPBadRequest(text="missing compact state services")
  invalid = [service for service in services if not hub.is_compact_service(service)]
  if invalid:
    raise web.HTTPNotFound(text=f"unknown compact state services: {','.join(invalid)}")

  ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1024 * 1024, compress=False)
  await ws.prepare(request)
  await ws.send_str(json.dumps({
    "mode": "carrot-state-v1",
    "services": list(dict.fromkeys(services)),
  }, separators=(",", ":")))
  await hub.register_compact_many(services, ws)
  try:
    async for msg in ws:
      # Browser protocol ping/pong isn't visible to JavaScript. A fixed,
      # read-only heartbeat also works while parked publishers are absent.
      if msg.type == WSMsgType.TEXT and msg.data == '{"type":"ping"}':
        await ws.send_str('{"type":"pong"}')
      if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.ERROR):
        break
  finally:
    await hub.unregister_client(ws)

  return ws


async def ws_camera(request: web.Request) -> web.WebSocketResponse:
  hub: CameraWsHub | None = request.app.get("realtime_camera_hub")
  if hub is None:
    raise web.HTTPServiceUnavailable(text="realtime camera hub unavailable")
  return await hub.ws_camera(request)


@cache
def _cockpit_translations():
  from openpilot.system.ui.lib.multilang import TRANSLATIONS_DIR, load_translations
  return load_translations(TRANSLATIONS_DIR.joinpath('app_zh-CHT.po'))[0]


def _rear_sensed(params):
  """Whether this car tells what is beside and behind it. None while the car is not known yet."""
  from openpilot.cereal import car
  from openpilot.selfdrive.ui.lane_suggestion import senses_rear
  raw = params.get('CarParams')
  if not raw:
    return None
  with car.CarParams.from_bytes(raw) as cp:
    return senses_rear(cp)


def _steering(params):
  """[steering wheel angle for one degree of the wheels, wheelbase in m] of this car, None while it is not known."""
  from openpilot.cereal import car
  raw = params.get('CarParams')
  if not raw:
    return None
  with car.CarParams.from_bytes(raw) as cp:
    return [round(cp.steerRatio, 2), round(cp.wheelbase, 3)] if 5 < cp.steerRatio < 30 and 1.5 < cp.wheelbase < 5 else None


def _parking_sensors(params):
  """(CAN feed, the car's own parking sensors, its yaw rate), False for cars that do not tell them this way and None while the car is not known."""
  from openpilot.cereal import car
  from openpilot.selfdrive.ui.parking_sensors import CanFeed, ParkingSensors, YawSensor, sensor_bus
  raw = params.get('CarParams')
  if not raw:
    return None
  with car.CarParams.from_bytes(raw) as cp:
    bus = sensor_bus(cp)
  if bus is None:
    return False
  feed = CanFeed()
  return feed, ParkingSensors(bus, lambda: feed.raws), YawSensor(bus)


def _suggestion(state, sm, now, translations):
  """The free place beside us as on the device's own screen, with its words."""
  from openpilot.selfdrive.ui.driving_intent import turn_near
  from openpilot.selfdrive.ui.lane_suggestion import LaneSuggester, suggestion_text
  value = state.setdefault('suggester', LaneSuggester()).update(sm, now, rear_sensed=bool(state.get('rear_sensed')), enabled=state.get('suggest', False),
                                                                turn_near=turn_near(sm, now), style=state.get('style'))
  words = suggestion_text(value, state.get('auto_lane', False) and 'map_facts' in state and state['map_facts'].motorway)
  return None if value is None else {**value, 'words': [translations.get(word) or word for word in words] if words else None}


def _scene_light(state, sm, now):
  """Day, night and tunnel as on the device's own screen, else from the same camera and map. None without either."""
  from openpilot.common.forced_offroad import fresh
  from openpilot.selfdrive.ui.onroad.scene_light import SceneLight, read_light, shared_span
  from openpilot.selfdrive.ui.onroad.scene_place import MapPlace
  shown = read_light(now)
  if shown is not None:
    return shown
  if 'wideRoadCameraState' not in sm.valid or not fresh(sm, 'wideRoadCameraState', 2, now):
    return None
  light = state.setdefault('scene_light', SceneLight())
  place = state.setdefault('scene_place', MapPlace())
  place.find(now, sm['modelV2'] if fresh(sm, 'modelV2', .5, now) else None)
  speed = sm['carState'].vEgo if fresh(sm, 'carState', .5, now) else 0.
  light.update(1, now, max(100. - sm['wideRoadCameraState'].exposureValPercent, 0.), speed, place.tunnel, place.located)
  return {'night': light.night, 'tunnel': light.inside, 'ambient': light.ambient, 'outside': light.outside, 'span': shared_span(light.tunnel)}


def _road_paint(state, sm, now, car):
  """The painted lines that the C4's camera saw, for the cockpit's driving view."""
  from openpilot.common.forced_offroad import fresh
  from openpilot.selfdrive.ui.onroad.scene_occupancy import camera_clock
  from openpilot.selfdrive.ui.onroad.scene_road_paint import read_paint
  from openpilot.selfdrive.ui.paint_hold import PaintHold
  hold = state.setdefault('paint_hold', PaintHold())
  forward = car is not None and car.gearShifter != 'reverse'
  return hold.update(now, read_paint(), camera_clock(), sm['modelV2'] if forward and fresh(sm, 'modelV2', .5, now) else None, car.vEgo if car else 0.)


def _scene_status(state):
  from openpilot.cereal import messaging
  from openpilot.common.forced_offroad import fresh
  from openpilot.selfdrive.controls.radar_constants import RADAR_TO_CAMERA
  from openpilot.selfdrive.ui.camera_sign import CameraSign
  from openpilot.selfdrive.ui.driving_intent import SERVICES, CornerVehicles, RadarVehicles, corner_observations, driving_intent, parking_sectors
  from opendbc.car.moving_contacts import turn_rate
  from openpilot.selfdrive.ui.onroad.scene_hold import SceneHold
  from openpilot.selfdrive.ui.onroad.scene_objects import cockpit_classifications, signal_hint
  from openpilot.selfdrive.ui.onroad.scene_parked import ParkingLot, merged
  from openpilot.selfdrive.ui.onroad.scene_parking import ParkingSpaces
  from openpilot.selfdrive.ui.onroad.scene_radar_classes import RadarClasses
  from openpilot.selfdrive.ui.near_car import NearCar, slow
  from openpilot.selfdrive.ui.parking_guide import Car as GuidedCar, ParkingGuide
  from openpilot.selfdrive.ui.scc_lead_monitor import SccLeadMonitor
  from openpilot.selfdrive.ui.side_handover import SideHandover, gather
  from openpilot.selfdrive.ui.map_facts import MapFacts, edges
  from openpilot.selfdrive.ui.map_signal import MapSignal
  from openpilot.selfdrive.ui.signal_hold import SignalHold
  from openpilot.selfdrive.ui.surroundings import Surroundings
  from openpilot.selfdrive.navigation.takeovers import asked
  from openpilot.selfdrive.ui.vehicle_headings import Headings, radar_targets, told_headings

  if 'scene_sm' not in state:
    from openpilot.common.quiet_messaging import quiet
    state['scene_sm'] = quiet(messaging.SubMaster, [*SERVICES, 'radarState', 'wideRoadCameraState'])
  sm = state['scene_sm']
  sm.update(0)
  now = time.monotonic()
  if 'scc_monitor' not in state:
    state['scc_monitor'] = SccLeadMonitor()
  display = driving_intent(sm, now, scc_monitor=state['scc_monitor'])
  display['signKph'] = state.setdefault('camera_sign', CameraSign()).read(now)
  translations = _cockpit_translations()
  for key in ('lane', 'reason'):
    display[key] = translations.get(display[key]) or display[key]
  if display['laneDetail']:
    words, value = display['laneDetail']
    words = translations.get(words) or words
    display['laneDetail'] = words if value is None else words.format(value)
  if display['navigation']:
    label, distance = display['navigation']
    display['navigation'] = (translations.get(label) or label, distance)
  rows, display['sceneTtlMs'], display['signalHeads'], display['signalTtlMs'], stamp, lenses = cockpit_classifications(
    now, with_stamp=True, with_lenses=True)
  display['signalHint'], display['signalHintTtlMs'] = signal_hint(sm, now)
  # The same memory as on the device: one picture without the light does not switch it off.
  car = sm['carState'] if fresh(sm, 'carState', .5, now) and sm['carState'].canValid and not sm['carState'].canTimeout else None
  planner = 0
  if fresh(sm, 'longitudinalPlan', .5, now) and not sm['longitudinalPlan'].signalDetectionSuspended:
    planner = sm['longitudinalPlan'].trafficState
  display['signalHeads'], display['signalHint'], display['signalLamp'] = state.setdefault('signal_hold', SignalHold()).update(
    now, tuple(display['signalHeads']), display['signalHint'], planner, *((car.vEgo, turn_rate(car.vEgo, car.steeringAngleDeg)) if car else ()))
  path = None
  if fresh(sm, 'modelV2', .5, now) and len(sm['modelV2'].position.x) > 1:
    way = sm['modelV2'].position
    def path(d):
      import numpy as np
      return float(np.interp(d, way.x, way.y))
  display['signalHeads'], display['signalHint'], display['signalLamp'], distance = state.setdefault('map_signal', MapSignal()).update(
    now, car.vEgo if car else 0., display['signalHeads'], display['signalHint'], display['signalLamp'], planner, path)
  facts = state.setdefault('map_facts', MapFacts())
  facts.update(now, car.vEgo if car else 0., distance, edges(sm['modelV2']) if path is not None else (None, None))
  display['mapFacts'] = facts.shared()
  display['roadPaint'] = _road_paint(state, sm, now, car)
  display['signalDistance'] = None if distance is None else round(distance, 1)
  display['signalTtlMs'] = display['signalHintTtlMs'] = 700
  if 'radar_classes' not in state:
    state['radar_classes'] = RadarClasses()
  display['sceneObjects'], display['radarSceneObjects'] = state['radar_classes'].resolve(sm, rows, stamp, now)
  display['light'] = _scene_light(state, sm, now)
  # The same switch as on the device: the path flows in rainbow colors while it steers.
  if now >= state.get('rainbow_next', 0.):
    from openpilot.common.params import Params
    params = Params()
    state['rainbow_next'], state['rainbow'] = now + 2., params.get_bool('RainbowMode')
    state['suggest'] = params.get_bool('SuggestLaneChange')
    state['auto_lane'] = params.get_bool('AutoLaneChange')
    state['style'] = params.get_int('LongitudinalPersonality') if params.get_bool('DrivingStyles') else None
    state['surround'] = params.get_bool('ShowSurroundings')
    if state.get('rear_sensed') is None:
      state['rear_sensed'] = _rear_sensed(params)
    if state.get('steering') is None:
      state['steering'] = _steering(params)
    if state.get('parking_sensors') is None:
      state['parking_sensors'] = _parking_sensors(params)
  display['rainbow'] = state['rainbow'] and fresh(sm, 'carControl', .5, now) and sm['carControl'].latActive
  display['suggestion'] = _suggestion(state, sm, now, translations)
  display['takeover'] = asked(now)
  display['surroundings'] = {**state.setdefault('surroundings', Surroundings()).update(sm, now, facts.lanes), 'on': state['surround']}
  display['corners'] = display['headings'] = ()
  display['parkingSectors'] = ()
  radar = sm['radarState'] if fresh(sm, 'radarState', .5, now) else None
  standing = state.setdefault('radar_vehicles', RadarVehicles()).standing(radar, car, now, sm['liveTracks'] if fresh(sm, 'liveTracks', .35, now) else None)
  display['standingRadar'] = sorted(standing)
  tracks = None
  if (fresh(sm, 'liveTracks', .35, now) and fresh(sm, 'carState', .5, now) and
      sm['carState'].canValid and not sm['carState'].canTimeout):
    tracks = sm['liveTracks']
    # Every return counts for the distance rings, only vehicles are drawn.
    returns, sides = corner_observations(tracks, now)
    display['parkingSectors'] = parking_sectors(returns, sides)
    if 'corner_vehicles' not in state:
      state['corner_vehicles'] = CornerVehicles()
    display['corners'] = state['corner_vehicles'].positions(tracks, sm['carState'], now)
    headings = state.setdefault('headings', Headings())
    path = sm['modelV2'].position if fresh(sm, 'modelV2', .5, now) else None
    stamp = sm.logMonoTime['liveTracks'] / 1e9
    if stamp != headings.last:
      headings.update(radar_targets(tracks), sm['carState'].vEgo, sm['carState'].steeringAngleDeg, stamp,
                      (path.x, path.y) if path is not None else None, told_headings(tracks))
    display['headings'] = [(round(d, 1), round(y, 1), round(angle, 3), ':'.join(map(str, key))) for d, y, angle, key in headings.rows]
    expires = min(sm.logMonoTime['liveTracks'] / 1e9 + .35, sm.logMonoTime['carState'] / 1e9 + .5)
    if tracks.cornerScanMonoTime and now <= tracks.cornerScanMonoTime / 1e9 + .5:
      expires = min(expires, tracks.cornerScanMonoTime / 1e9 + .5)
    display['cornerTtlMs'] = max(0, round((expires - now) * 1000))
  if car is not None:
    # A picture is examined every one to two seconds only. Move its objects on until the next one.
    measured = [(d + RADAR_TO_CAMERA, y) for _, d, y, _ in gather((), radar, standing, display['corners'], car)]
    if radar is not None:
      measured += [(lead.dRel + RADAR_TO_CAMERA, -lead.yRel) for lead in (radar.leadOne, radar.leadTwo, *radar.leadsCenter)
                   if lead.status and lead.radar and lead.radarTrackId not in standing]
    display['sceneObjects'] = list(state.setdefault('scene_hold', SceneHold()).update(
      display['sceneObjects'], stamp, lenses, car.vEgo, turn_rate(car.vEgo, car.steeringAngleDeg), now,
      measured + [(row[1], row[2]) for row in display['radarSceneObjects']]))
    if display['sceneObjects']:
      display['sceneTtlMs'] = max(display['sceneTtlMs'], 450)
    handover = state.setdefault('handover', SideHandover())
    seen = nearby = gather((*display['sceneObjects'], *display['radarSceneObjects']), radar, standing, display['corners'], car)
    beside = handover.update(seen, car.vEgo, (car.leftBlindspot, car.rightBlindspot), now, front_corners=handover.front_corners(tracks, now))
    display['radarSceneObjects'] = [*display['radarSceneObjects'],
                                    *((kind, d + RADAR_TO_CAMERA, y, None, f'handover:{number}', 400, v) for kind, d, y, number, v, _ in beside)]
  display['parkingSpaces'], display['parkingSeen'], display['parkingZones'], display['parkingGuide'] = [], None, None, None
  zones = None
  lot, turned, guide = {}, None, state.get('parking_guide')
  if guide is None:
    guide = state['parking_guide'] = ParkingGuide()
  if guide.car is None and state.get('steering'):
    guide.car = GuidedCar(*state['steering'])
  display['steering'] = state.get('steering')
  if car is not None:
    speed = -car.vEgo if car.gearShifter == 'reverse' else car.vEgo
    turn = turn_rate(speed, car.steeringAngleDeg)
    screen = state.setdefault('parking_spaces', ParkingSpaces())
    found = screen.update(now, speed, turn)
    backing = speed < 0 or car.gearShifter in ('reverse', 'park')
    if state.get('parking_sensors') and (guide.phase or backing or slow(car)):
      feed, sensors, yaw = state['parking_sensors']
      raws = feed.read()
      zones = sensors.read(now)
      if guide.phase or backing:
        display['parkingZones'] = zones
      turned = yaw.turned(raws, car.vEgo < .03)  # in P as well, to know its zero before the car leaves
    if backing:  # what the cameras have seen of the ground, for the view while reversing
      display['parkingSeen'] = screen.seen
    vehicles = [(row[0], row[1], row[2], row[3]) for row in (*display['sceneObjects'], *display['radarSceneObjects']) if row[0] != 'person']
    vehicles += [('car', d + RADAR_TO_CAMERA, y, None) for d, y, *_ in display['corners']] + (
      [('car', lead.dRel + RADAR_TO_CAMERA, -lead.yRel, None) for lead in (radar.leadOne, radar.leadTwo)
       if lead.status and lead.radarTrackId not in standing] if radar is not None else [])
    lot, _ = state.setdefault('parking_lot', ParkingLot()).arrange(found, merged(vehicles), now, speed, turn)
    display['reversing'] = speed < 0
    # [number, corners from the camera, 0 marked, 1 taken, 2 the nearest free one, 3 free, kind and angle of the vehicle that stands in it]
    display['parkingSpaces'] = [[number, [[round(x, 2), round(y, 2)] for x, y in row.corners], row.state,
                                 [row.vehicle[0], round(row.vehicle[3], 3)] if row.vehicle else None] for number, row in lot.items()]
    if car.gearShifter == 'drive' and speed < 12 / 3.6 and not guide.phase:
      guide.offer(lot)
    elif not guide.phase:
      guide.offers, guide.reason = [], None
  display['nearCar'] = state.setdefault('near_car', NearCar()).update(now, car, zones, nearby if car is not None else ())
  state['parking_rows'] = lot
  guide.can_keep = car is not None and car.gearShifter == 'park' and car.vEgo < .03 and bool(state.get('parking_sensors'))
  guide.update(now, speed if car is not None else 0., car.steeringAngleDeg if car is not None else None, str(car.gearShifter) if car is not None else '',
               lot, turned)
  display['parkingGuide'] = guide.shared(display['parkingZones'])
  return display


async def planner_status(request: web.Request) -> web.Response:
  from openpilot.cereal import messaging
  from openpilot.common.forced_offroad import fresh
  from openpilot.selfdrive.navigation.helpers import nearby_maneuver

  state = request.app["planner_status_reader"]
  if getattr(request, 'query', {}).get('display') == '1':
    return web.json_response(_scene_status(state), headers={'Cache-Control': 'no-store'})
  if 'sm' not in state:
    from openpilot.common.quiet_messaging import quiet
    state["sm"] = quiet(messaging.SubMaster, ["longitudinalPlan", "controlsState", "carControl", "carState", "navRoute",
                                              "navInstructionCarrot", "mapRenderState"])
  sm = state["sm"]
  sm.update(0)
  now = time.monotonic()
  result = {}
  if fresh(sm, "longitudinalPlan", .5, now):
    plan = sm["longitudinalPlan"]
    result["profile"] = plan.plannerProfile
    if plan.plannerProfile == 'formosa10' and getattr(plan, 'cameraLimitKph', 0):
      result["cameraLimitKph"] = plan.cameraLimitKph
      result["effectiveCeilingKph"] = plan.cruiseTarget
    if plan.visionPlannerSetup:
      result["setup"] = plan.visionPlannerSetup
    if plan.speedConstraint == "stockLong":
      result["speed"] = "stockLong"
    elif fresh(sm, "carControl", .5, now):
      result["speed"] = plan.speedConstraint if sm["carControl"].longActive else "inactive"
      mode = getattr(plan, "longitudinalMode", "")
      if sm["carControl"].longActive and mode:
        result["longitudinalMode"] = mode
  if fresh(sm, "carState", .5, now):
    from openpilot.selfdrive.car.cruise import V_CRUISE_MAX, V_CRUISE_UNSET
    ceiling = sm["carState"].vCruise
    if 0 < ceiling < V_CRUISE_UNSET:
      result["cruiseCeilingKph"] = round(min(ceiling, V_CRUISE_MAX), 1) if result.get("profile") in ("visionE2e", "upstream", "sunny", "sunnyRelease", "sunnyVision", "formosa10") else round(ceiling, 1)
  if fresh(sm, "controlsState", .5, now):
    result["steering"] = sm["controlsState"].steeringInfluence
  if fresh(sm, "mapRenderState", 1.5, now) and fresh(sm, "navRoute", 5., now):
    report, route = sm["mapRenderState"], sm["navRoute"]
    if (report.carrotRouteId and report.carrotRouteId == route.carrotRouteId and len(route.coordinates) >= 2
        and report.locationMonoTime and 0 <= now - report.locationMonoTime * 1e-9 < 2. and report.routeMatch != "unavailable"):
      result["routeCheck"] = str(report.routeMatch)
      if report.routeMatch == "matched" and fresh(sm, "carState", .5, now) and fresh(sm, "navInstructionCarrot", 2., now):
        maneuver = nearby_maneuver(sm, int(now * 1e9), sm["carState"].vEgo)
        if maneuver:
          result["approachManeuver"] = maneuver
  return web.json_response(result, headers={"Cache-Control": "no-store"})


def register(app: web.Application) -> None:
  from .live_yolo import live_yolo
  app.router.add_get("/api/cockpit/live-yolo", live_yolo)
  app["planner_status_reader"] = {}
  app.router.add_get("/api/planner/status", planner_status)
  app.router.add_get("/ws/compact_state", ws_compact_state)
  app.router.add_get("/ws/raw_multiplex", ws_raw_multiplex)
  app.router.add_get("/ws/raw/{service}", ws_raw)
  app.router.add_get("/ws/camera/{camera}", ws_camera)
