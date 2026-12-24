#!/usr/bin/env python3
"""Keeps the map around the car and the car's place on it ready for the device's 3D scene. Display only, no network."""
import json
import os
import time
from pathlib import Path

import numpy as np

from openpilot.selfdrive.navigation import scene_pose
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


def main():
  from openpilot.cereal import messaging
  from openpilot.common.swaglog import cloudlog
  from openpilot.selfdrive.carrot.server.config import CARROT_DATA_DIR, CARROT_WEB_SETTINGS_PATH
  from openpilot.selfdrive.navigation.helpers import gps_course, latest_gps_source

  os.nice(15)
  cores = os.sched_getaffinity(0) & {0, 1, 2, 3}
  if cores:
    os.sched_setaffinity(0, cores)
  for path in (WORLD, POSE):
    path.unlink(missing_ok=True)
  sm = messaging.SubMaster(list(scene_pose.SERVICES))
  heading, surroundings = scene_pose.Heading(), Surroundings(Path(CARROT_DATA_DIR) / 'maps')
  enabled, next_check, next_world = True, 0.0, 0.0
  while True:
    started = time.monotonic()
    if started >= next_check:
      enabled, next_check = wanted(CARROT_WEB_SETTINGS_PATH), started + 3
      if not enabled:
        POSE.unlink(missing_ok=True)
    if not enabled:
      time.sleep(1)
      continue
    sm.update(0)
    try:
      pose = scene_pose.sample(sm, heading, latest_gps_source, gps_course)
      if pose is not None:
        text = json.dumps(pose).encode()
        write(POSE, lambda f, text=text: f.write(text))
        if started >= next_world:
          next_world = started + 1
          world = surroundings.update(pose['lat'], pose['lon'], started)
          if world is not None:
            write_world(world)
    except Exception:  # the scene also works without a map
      cloudlog.exception('sceneworldd')
      next_world = started + 10
    time.sleep(max(0.01, PERIOD - (time.monotonic() - started)))


if __name__ == '__main__':
  main()
