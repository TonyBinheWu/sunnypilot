import asyncio
import json
from types import SimpleNamespace

from openpilot.selfdrive.carrot.server.features.parking_guide import api_guide
from openpilot.selfdrive.ui.tests.test_parking_guide import World


def ask(state, body):
  async def read():
    return body
  answer = asyncio.run(api_guide(SimpleNamespace(app={'planner_status_reader': state}, json=read)))
  return answer.status, json.loads(answer.text)


def test_the_driver_starts_and_ends_it():
  world = World()
  state = {'parking_guide': world.guide, 'parking_rows': world.spaces()}
  assert ask(state, {'action': 'start', 'space': 10}) == (200, {'ok': True}) and world.guide.phase == 'forward'
  assert ask(state, {'action': 'stop'}) == (200, {'ok': True}) and world.guide.phase is None


def test_what_cannot_be_started():
  world = World(lateral=2.2)
  state = {'parking_guide': world.guide, 'parking_rows': world.spaces()}
  assert ask(state, {'action': 'start', 'space': 10}) == (409, {'ok': False, 'error': 'near'})
  assert ask({}, {'action': 'start', 'space': 10})[0] == 409
  for bad in ({}, [], {'action': 'drive'}, {'action': 'start'}, {'action': 'start', 'space': True}):
    assert ask(state, bad)[0] == 400
