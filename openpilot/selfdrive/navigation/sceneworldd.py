#!/usr/bin/env python3
"""Keeps the map around the car and the car's place on it ready for the device's 3D scene, and the bends of the road
ahead for the map curve speed. No network."""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from openpilot.selfdrive.navigation import road_ahead, scene_pose
from openpilot.selfdrive.navigation.scene_world import Surroundings

SHM = Path('/dev/shm')
WORLD, POSE = SHM / 'carrot_scene_world.npz', SHM / 'carrot_scene_pose.json'
PERIOD = 0.1


def wanted(path):
  """The switch of the map page. On unless it was turned off."""
  try:
    return json.loads(Path(path).read_bytes()).get('vision_osm_world') is not False
  except (OSError, ValueError, AttributeError):
    return True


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
    self.scene, self.curves = True, False
    self.pool, self.job, self.next = ThreadPoolExecutor(1, thread_name_prefix='scene-world'), None, 0.0

  def _gather(self, pose, now):
    if self.curves:  # first, the car waits for it
      row = {'time': pose['time'], 'bends': self.road.update(pose['lat'], pose['lon'], pose['heading'], now)}
      write(road_ahead.FILE, lambda f: f.write(json.dumps(row).encode()))
    world = self.surroundings.update(pose['lat'], pose['lon'], now) if self.scene else None
    if world is not None:
      self.write(world)

  def update(self, pose, now):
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
      self.job = self.pool.submit(self._gather, dict(pose), now)


def main():
  from openpilot.cereal import messaging
  from openpilot.common.params import Params
  from openpilot.common.swaglog import cloudlog
  from openpilot.selfdrive.carrot.server.config import CARROT_DATA_DIR, CARROT_WEB_SETTINGS_PATH
  from openpilot.selfdrive.navigation.helpers import gps_course, latest_gps_source

  os.nice(15)
  cores = os.sched_getaffinity(0) & {0, 1, 2, 3}
  if cores:
    os.sched_setaffinity(0, cores)
  for path in (WORLD, POSE, road_ahead.FILE):
    path.unlink(missing_ok=True)
  sm = messaging.SubMaster(list(scene_pose.SERVICES))
  heading, gatherer = scene_pose.Heading(), Gatherer(Surroundings(Path(CARROT_DATA_DIR) / 'maps'))
  params, enabled, next_check = Params(), True, 0.0
  while True:
    started = time.monotonic()
    if started >= next_check:
      gatherer.scene, gatherer.curves = wanted(CARROT_WEB_SETTINGS_PATH), params.get_bool('SunnyMapCurve')
      enabled, next_check = gatherer.scene or gatherer.curves, started + 3
      if not gatherer.scene:
        POSE.unlink(missing_ok=True)
    if not enabled:
      time.sleep(1)
      continue
    sm.update(0)
    try:
      pose = scene_pose.sample(sm, heading, latest_gps_source, gps_course)
      if pose is not None:
        text = json.dumps(pose).encode()
        if gatherer.scene:
          write(POSE, lambda f, text=text: f.write(text))
        gatherer.update(pose, started)
    except Exception:  # the scene also works without a map
      cloudlog.exception('sceneworldd')
    time.sleep(max(0.01, PERIOD - (time.monotonic() - started)))


if __name__ == '__main__':
  main()
