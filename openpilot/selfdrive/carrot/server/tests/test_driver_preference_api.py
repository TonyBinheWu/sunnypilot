import asyncio
import json
import sys
import time
from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from openpilot.selfdrive.carrot.server.features.dashcam import driver_preference_api as api


def test_training_cannot_include_any_segment_of_heldout_route(monkeypatch):
  catalog = [{'route': name, 'segmentFolders': [name + '--0', name + '--1']} for name in ('alpha', 'beta')]
  monkeypatch.setattr(api, 'segment_is_complete', lambda name: True)
  assert api.plan_job({'training': ['alpha'], 'test': 'beta'}, catalog)['test'] == ['beta--0', 'beta--1']
  for body in ({'training': ['alpha'], 'test': 'alpha'}, {'training': ['../outside'], 'test': 'beta'}):
    with pytest.raises(ValueError):
      api.plan_job(body, catalog)
  monkeypatch.setattr(api, 'segment_is_complete', lambda name: name != 'beta--1')
  with pytest.raises(ValueError, match='unfinished_route'):
    api.plan_job({'training': ['alpha'], 'test': 'beta'}, catalog)


def test_device_state_and_physical_ignition_gate():
  class States(dict):
    def update(self, timeout):
      pass

  sm = States(deviceState=SimpleNamespace(started=False, thermalStatus='green'), pandaStates=[SimpleNamespace(ignitionLine=False, ignitionCan=False)])
  sm.logMonoTime = dict.fromkeys(sm, time.monotonic_ns())
  sm.valid = sm.seen = dict.fromkeys(sm, True)
  params = SimpleNamespace(get_bool=lambda k: k == 'IsOffroad')
  assert api.parked(sm, params)
  sm['pandaStates'][0].ignitionCan = True
  assert not api.parked(sm, params)
  sm['pandaStates'][0].ignitionCan = False
  sm.logMonoTime['deviceState'] = 0
  assert not api.parked(sm, params)


def test_ignition_during_work_reaps_child_and_retains_pending(monkeypatch, tmp_path):
  async def scenario():
    job = api.ReplayJob(tmp_path)
    job.save(pending={'training': ['a'], 'test': ['b']})
    original = asyncio.create_subprocess_exec
    children = []

    async def launch(*args, **kw):
      p = await original(sys.executable, '-c', 'import time; time.sleep(20)', **kw)
      children.append(p)
      return p

    parked_values = iter([True, False])
    monkeypatch.setattr(api.asyncio, 'create_subprocess_exec', launch)
    monkeypatch.setattr(api, 'parked', lambda *_: next(parked_values))
    assert await job.work({}, None, None) is None
    assert children[0].returncode is not None
    assert json.loads(job.path.read_text())['pending']

  asyncio.run(scenario())


def test_onroad_child_uses_cpu_and_stops_when_ignition_turns_off(tmp_path, monkeypatch):
  async def scenario():
    job = api.ReplayJob(tmp_path)
    job.save(learnOnroad=True)
    active = True
    ready = asyncio.Event()
    original = asyncio.create_subprocess_exec
    children = []

    async def launch(*args, **kw):
      assert kw['env']['DEV'] == 'CPU' and kw['env']['CPU_COUNT'] == '1'
      children.append(await original(sys.executable, '-c', 'import time; time.sleep(20)', **kw))
      ready.set()
      return children[0]

    monkeypatch.setattr(api.asyncio, 'create_subprocess_exec', launch)
    params = SimpleNamespace(get_bool=lambda k: active if k == 'IsOnroad' else not active)
    job.start_online({'params': params})
    try:
      await asyncio.wait_for(ready.wait(), 3)
      active = False
      await asyncio.wait_for(children[0].wait(), 3)
      assert len(children) == 1 and job.data['learnOnroad']
    finally:
      await job.stop_online()
  asyncio.run(scenario())


def test_queue_survives_restart_and_cancel_through_http(tmp_path, monkeypatch):
  monkeypatch.setattr(api, 'CARROT_STATE_DIR', str(tmp_path))
  monkeypatch.setattr(api, 'build_routes', lambda: [{'route': r, 'segmentFolders': [r + '--0']} for r in ('a', 'b')])
  monkeypatch.setattr(api, 'segment_is_complete', lambda _: True)

  async def waiting(self, app):
    await asyncio.Event().wait()

  monkeypatch.setattr(api.ReplayJob, 'run', waiting)

  async def scenario():
    path = '/api/dashcam/driver-preference'
    for restarted in (False, True):
      app = web.Application()
      api.register(app)
      async with TestClient(TestServer(app)) as client:
        origin = str(client.make_url('/')).rstrip('/')
        headers = {'Origin': origin}
        if not restarted:
          data = {'training': ['a'], 'test': 'b'}
          assert (await client.post(path, json=data)).status == 403
          assert (await client.post(path, json=data, headers=headers)).status == 200
          assert (await client.post(path, json=data, headers=headers)).status == 409
        state = await (await client.get(path)).json()
        assert state['pending'] and state['phase'] == 'waiting_park' and state['testRoute'] == 'b'
        assert state['online']['enabled'] is restarted
        if not restarted:
          res = await client.post(path, json={'learnOnroad': True}, headers=headers)
          assert (await res.json())['online']['enabled']
        if restarted:
          state = await (await client.post(path, json={'cancel': True}, headers=headers)).json()
          assert not state['pending']
          res = await client.post(path, json={'learnOnroad': False}, headers=headers)
          assert (await res.json())['online'] == {'enabled': False, 'phase': 'off'}

  asyncio.run(scenario())
