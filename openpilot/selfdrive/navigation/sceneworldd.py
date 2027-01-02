#!/usr/bin/env python3
"""Keeps the map around the car and the car's place on it ready for the device's 3D scene, and the bends of the road
ahead for the map curve speed. No network."""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from openpilot.selfdrive.navigation import auto_lane_change, bus_signal, courtesy, label_moments, lane_belief, takeovers, road_ahead, road_facts
from openpilot.selfdrive.navigation import road_manners, road_signals
from openpilot.selfdrive.navigation import scene_pose
from openpilot.selfdrive.navigation.last_place import PlaceKeeper
from openpilot.selfdrive.navigation.scene_world import Surroundings

SHM = Path('/dev/shm')
WORLD, POSE = SHM / 'carrot_scene_world.npz', SHM / 'carrot_scene_pose.json'
PERIOD = 0.1


def write(path, use):
  """Readers see the old or the new file, never half of one."""
  temporary = path.with_name(path.name + '.tmp')
  with temporary.open('wb') as f:
    use(f)
  os.replace(temporary, path)


def write_world(world, path=WORLD):
  arrays = {'flat_' + name: quads for name, quads in world.flat.items()}
  write(path, lambda f: np.savez(f, origin=np.array([world.lat, world.lon]), walls=world.walls, lines=world.lines, tunnels=world.tunnels, **arrays))


class Gatherer:
  """Gathers the surroundings beside the position. The first look at a city tile takes seconds on the device's small cores."""
  def __init__(self, surroundings, write=write_world):
    self.surroundings, self.write = surroundings, write
    self.road = road_ahead.RoadAhead(lambda x, y, now: surroundings._tile(x, y, now))
    self.lights, self.signals = None, False  # places of traffic lights, whether they are wanted
    self.lanes = None  # how many the road has
    self.place, self.road_now = False, None  # whether lane changes by itself need to know the road, and lane_belief.Road
    self.facts, self.off = None, road_facts.OFF  # exits, bridges and so on, switches of those that are not wanted
    self.curves, self.meets = False, None  # places of junctions and how far the car had driven
    self.manners, self.world, self.lit, self.rails = False, None, None, ()  # road_manners.py: wanted, the surroundings, and lights and how far we had driven
    self.pool, self.job, self.next = ThreadPoolExecutor(1, thread_name_prefix='scene-world'), None, 0.0

  def _gather(self, pose, now, driven):
    slow = pose.get('speed', courtesy.SLOW) < courtesy.SLOW
    told = self.place or self.manners or not self.off >= road_facts.OFF
    if self.curves or slow or self.signals or told:  # first, the car waits for it
      row = {'time': pose['time'], 'bends': self.road.update(pose['lat'], pose['lon'], pose['heading'], now, meets=slow)}
      if self.curves:
        write(road_ahead.FILE, lambda f: f.write(json.dumps(row).encode()))
      self.meets = self.road.meets, driven
      if self.signals or told:
        self.lights = self.lights or road_signals.RoadSignals()
        lights = road_signals.row(pose['time'], self.road, self.lights, pose['lat'], pose['lon'])
        self.lit = lights['signals'], driven
        if self.manners and self.facts is not None:  # also when the screens do not show them
          found = self.facts.ahead(pose['lat'], pose['lon'], self.road.path, self.road.road, self.road.kinds, self.road.bridge)
          self.rails = [point[0] for point in found['points'] if point[1] == 'rail']
      if self.signals:
        write(road_signals.FILE, lambda f: f.write(json.dumps(lights).encode()))
      if told:
        self.facts = self.facts or road_facts.RoadFacts()
        self.lanes = self.lanes or road_facts.RoadLanes()
        facts = road_facts.row(pose['time'], self.road, self.facts, pose['lat'], pose['lon'], self.off, lights['signals'], self.lanes)
        write(road_facts.FILE, lambda f: f.write(json.dumps(facts, ensure_ascii=False).encode()))
        if self.place:
          self.road_now = None if self.road.road is None else lane_belief.Road(
            pose['time'], *self.road.road, facts['lanes'], self.facts.next_exit(pose['lat'], pose['lon'], self.road.path, self.road.road),
            tuple(lights['signals']), self.road.joins)
    world = self.surroundings.update(pose['lat'], pose['lon'], now)
    if world is not None:
      self.world = world
      self.write(world)

  def update(self, pose, now, driven=0.):
    """Raises what went wrong in the last round."""
    if self.job is not None:
      if not self.job.done():
        return
      job, self.job = self.job, None
      if job.exception() is not None:
        self.next = now + 10
        raise job.exception()
    if now >= self.next:
      self.next = now + 1
      self.job = self.pool.submit(self._gather, dict(pose), now, driven)


def main():
  from openpilot.cereal import messaging
  from openpilot.common.params import Params
  from openpilot.common.swaglog import cloudlog
  from openpilot.selfdrive.carrot.server.config import CARROT_DATA_DIR, CARROT_WEB_SETTINGS_PATH
  from openpilot.selfdrive.ui.onroad.scene_objects import PACKET, read_objects, read_scene
  from openpilot.selfdrive.ui.vehicle_headings import radar_targets
  from openpilot.selfdrive.navigation.helpers import gps_course, latest_gps_source

  os.nice(15)
  cores = os.sched_getaffinity(0) & {0, 1, 2, 3}
  if cores:
    os.sched_setaffinity(0, cores)
  for path in (WORLD, POSE, road_manners.FILE, road_ahead.FILE, road_signals.FILE, road_facts.FILE, takeovers.ASK):
    path.unlink(missing_ok=True)
  sm = messaging.SubMaster(list(dict.fromkeys([*scene_pose.SERVICES, *courtesy.SERVICES, *auto_lane_change.SERVICES])))
  heading, gatherer = scene_pose.Heading(), Gatherer(Surroundings(Path(CARROT_DATA_DIR) / 'maps'))
  params, next_check, keeper = Params(), 0.0, PlaceKeeper()
  recorder = courtesy.Recorder(lambda row: cloudlog.event('courtesy', **row))
  from openpilot.system.hardware.hw import Paths

  def keep_takeover(row):
    cloudlog.event('takeover', **row)
    takeovers.append(row)
  taken = takeovers.Takeovers(keep_takeover, takeovers.ask, lambda: takeovers.recording(Paths.log_root()))
  changer = auto_lane_change.AutoLaneChange(params)
  manners, eye = road_manners.Manners(params), bus_signal.Eye()
  moments = label_moments.LabelMoments(lambda row: cloudlog.event('label_moment', **row))
  while True:
    began = started = time.monotonic()
    if started >= next_check:
      # The surroundings also tell the tunnels, whether or not a screen draws the map
      gatherer.curves, next_check = params.get_bool('SunnyMapCurve'), started + 3
      gatherer.off = road_signals.switched_off(CARROT_WEB_SETTINGS_PATH)
      gatherer.signals = 'vision_map_signals' not in gatherer.off
      if not gatherer.signals:
        road_signals.FILE.unlink(missing_ok=True)
    sm.update(0)
    started = time.monotonic()  # after it: a message that came meanwhile would be from the future, and everything that needs it starts over
    gatherer.manners = manners.read(started)
    changer.calm, changer.joins_queue = manners.tunnel, manners.on[road_manners.QUEUE]
    try:
      if (side := changer.update(sm, started, gatherer.road_now)) is not None:
        cloudlog.event('auto_lane_change', side=side, why=changer.why, speed=float(sm['carState'].vEgo),
                       lanes=[round(value, 2) for value in changer.belief.chance or ()])
      gatherer.place = changer.active
    except Exception:
      cloudlog.exception('auto lane change')
    try:
      pose = scene_pose.sample(sm, heading, latest_gps_source, gps_course)
      if pose is not None:
        text = json.dumps(pose).encode()
        write(POSE, lambda f, text=text: f.write(text))
        gatherer.update(pose, started, recorder.driven)
      meets, gatherer.meets = gatherer.meets, None
      if meets is not None:
        recorder.junctions_from(*meets)
      if (now_ := courtesy.sample(sm, started, read_objects, radar_targets)) is not None:
        recorder.update(started, *now_)
      if gatherer.manners or manners.told:
        car, radar = sm['carState'], sm['radarState'].leadOne if sm.alive['radarState'] and sm.valid['radarState'] else None
        lit, at = gatherer.lit or ((), 0.)
        manners.update(started, car if sm.valid['carState'] and sm.alive['carState'] else None,
                       (float(radar.dRel), float(radar.vLead)) if radar is not None and radar.status else None, recorder.places,
                       [d + at - courtesy.FRONT for d in lit], recorder.driven,
                       [(row[0], row[1] - courtesy.FRONT, row[2]) for row in read_objects(started)] if manners.on[road_manners.BIKES] else (),
                       None if pose is None else road_manners.long_tunnel(gatherer.world, pose['lat'], pose['lon'], pose['heading']), changer.queued,
                       [d + at - courtesy.FRONT for d in gatherer.rails],
                       read_scene(started, include_signals=True)[3] if manners.on[road_manners.SIGNALS] else (),
                       bus_signal.read(started, PACKET) if manners.on[road_manners.BUS] else (None, ()), eye)
      if sm.updated['carState'] and sm['carState'].canValid:
        taken.update(started, time.time(), sm['carState'], sm['carControl'] if sm.alive['carControl'] else None,  # noqa: TID251 - shown to people
                     sm.alive['modelV2'] and str(sm['modelV2'].meta.laneChangeState) != 'off')
      if started >= moments.next:
        moments.next = started + label_moments.EVERY
        if (now_ := label_moments.sample(sm, started, read_scene)) is not None:
          moments.update(started, *now_)
      if sm.updated['carState'] and sm['carState'].laneLineInfoMonoTime:
        moments.lines((sm['carState'].leftLaneLine, sm['carState'].rightLaneLine), started)
      if sm.valid['carState'] and sm.alive['carState']:
        keeper.update(started, pose, float(sm['carState'].vEgo), str(sm['carState'].gearShifter) == 'park')
    except Exception:  # the scene also works without a map
      cloudlog.exception('sceneworldd')
    time.sleep(max(0.01, PERIOD - (time.monotonic() - began)))


if __name__ == '__main__':
  main()
