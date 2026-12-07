"""Private, explicitly queued training on completed recordings. The server supervises the USB worker."""

import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import sys
import time

from aiohttp import web

from ...config import CARROT_STATE_DIR
from .catalog import build_routes, segment_is_complete, source_rlog
from .paths import segment_dir


def plan_job(body, catalog):
  training, test = body.get('training'), body.get('test')
  if (
    not isinstance(training, list)
    or not 1 <= len(training) <= 8
    or not isinstance(test, str)
    or any(not isinstance(r, str) for r in training)
    or len(set(training)) != len(training)
    or test in training
  ):
    raise ValueError('select_distinct_routes')
  routes = {r['route']: r['segmentFolders'] for r in catalog}
  if any(r not in routes for r in [*training, test]):
    raise ValueError('route_unavailable')
  train_segments = [s for r in training for s in routes[r]]
  test_segments = routes[test]
  if len(train_segments) + len(test_segments) > 360:
    raise ValueError('too_many_segments')
  if not all(segment_is_complete(s) for s in [*train_segments, *test_segments]):
    raise ValueError('unfinished_route')
  return {'training': train_segments, 'test': test_segments, 'trainingRoutes': training, 'testRoute': test}


def parked(sm, params):
  from openpilot.sunnypilot.formosalink.telemetry import source_valid

  sm.update(0)
  return bool(
    params
    and params.get_bool('IsOffroad')
    and not params.get_bool('IsOnroad')
    and source_valid(sm, 'deviceState', 2)
    and not sm['deviceState'].started
    and str(sm['deviceState'].thermalStatus) in ('green', 'yellow')
    and source_valid(sm, 'pandaStates', 2)
    and sm['pandaStates']
    and not any(p.ignitionLine or p.ignitionCan for p in sm['pandaStates'])
  )


def powered():
  from openpilot.system.hardware.usbgpu import check_usbgpu_power

  return check_usbgpu_power() is None


def recorded_inputs(job):
  def paths(segments):
    result = []
    for segment in segments:
      if not segment_is_complete(segment):
        raise ValueError('segment_unavailable')
      result.append((segment, source_rlog(segment_dir(segment))[0]))
    return result

  return {k: paths(job[k]) for k in ('training', 'test')}


class ReplayJob:
  def __init__(self, directory):
    self.path = Path(directory) / 'driver-preference.json'
    self.online_path = self.path.with_name('driver-preference-online.json')
    self.online_task = None
    self.online_phase = 'off'
    self.task = None
    self.lock = asyncio.Lock()
    self.phase = 'idle'
    self.data = {}

  def save(self, **fields):
    from openpilot.common.big_model_catalog import atomic_json

    updated = {**self.data, **fields}
    atomic_json(self.path, updated)
    self.data = updated

  def start(self, app):
    if self.data.get('pending') and (self.task is None or self.task.done()):
      self.phase = 'waiting_park'
      self.task = asyncio.create_task(self.run(app))

  def snapshot(self):
    pending = self.data.get('pending') or {}
    live = {'enabled': bool(self.data.get('learnOnroad')), 'phase': self.online_phase}
    if self.online_path.is_file():
      try:
        saved = json.loads(self.online_path.read_text())
        profile = saved['profiles'][saved['car']][saved['model']]
        live.update(car=saved['car'].partition('@')[0], model=saved['model'], updated=saved['updated'])
        live.update({k: profile[k] for k in ('gaps', 'stops', 'lastStop', 'lastGap') if k in profile})
        if count := profile.get('scoredGaps', 0):
          live.update(scoredGaps=count, gapMAE=profile['gapAbsError'] / count)
        if count := profile.get('scoredStops', 0):
          live.update(scoredStops=count, pairedStops=profile.get('pairedStops', 0))
          if paired := live['pairedStops']:
            live.update(largeMAE=profile['largeAbsError'] / paired, assistedMAE=profile['assistedAbsError'] / paired)
      except (ValueError, TypeError, KeyError, OSError):
        live['readError'] = True
    return {
      'phase': self.phase,
      'pending': bool(pending),
      'testRoute': pending.get('testRoute'),
      'error': self.data.get('error'),
      'last': self.data.get('last'),
      'online': live,
    }

  def start_online(self, app):
    if self.data.get('learnOnroad') and (self.online_task is None or self.online_task.done()):
      self.online_phase = 'waiting_drive'
      self.online_task = asyncio.create_task(self.monitor_online(app))

  async def monitor_online(self, app):
    child = None
    def driving():
      params = app.get('params')
      return params is not None and params.get_bool('IsOnroad') and not params.get_bool('IsOffroad')

    try:
      while True:
        if not driving():
          self.online_phase = 'waiting_drive'
          await asyncio.sleep(1)
          continue
        if self.online_phase == 'failed':
          await asyncio.sleep(1)
          continue
        try:
          child = await asyncio.create_subprocess_exec(sys.executable, '-m', 'openpilot.selfdrive.carrot.driver_preference.online',
            str(os.getpid()), str(self.online_path), env={**os.environ, 'DEV': 'CPU', 'CPU_COUNT': '1', 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1'})
        except OSError:
          self.online_phase = 'failed'
          continue
        self.online_phase = 'observing'
        while driving() and child.returncode is None:
          with suppress(TimeoutError):
            await asyncio.wait_for(child.wait(), .5)
        if child.returncode is None:
          await self.finish_online(child)
        elif driving():
          self.online_phase = 'failed'
        child = None
    finally:
      if child is not None and child.returncode is None:
        await self.finish_online(child)

  @staticmethod
  async def finish_online(child):
    with suppress(ProcessLookupError):
      child.terminate()
    try:
      await asyncio.wait_for(child.wait(), 2)
    except TimeoutError:
      with suppress(ProcessLookupError):
        child.kill()
      await child.wait()

  async def stop_online(self):
    if self.online_task is not None:
      self.online_task.cancel()
      with suppress(asyncio.CancelledError):
        await self.online_task
      self.online_task = None
    self.online_phase = 'off'

  async def work(self, inputs, sm, params):
    child = await asyncio.create_subprocess_exec(
      sys.executable,
      '-m',
      'openpilot.selfdrive.carrot.driver_preference.replay',
      str(os.getpid()),
      stdin=asyncio.subprocess.PIPE,
      stdout=asyncio.subprocess.PIPE,
      env={**os.environ, 'CPU_COUNT': '1', 'OPENBLAS_NUM_THREADS': '1', **({'DEV': 'CPU'} if inputs.get('backend') == 'CPU' else {})},
    )
    io = asyncio.create_task(child.communicate(json.dumps(inputs).encode()))
    try:
      started = time.monotonic()
      while not io.done():
        if not parked(sm, params):
          return None
        if time.monotonic() - started > 1800:
          raise ValueError('job_timed_out')
        await asyncio.sleep(0.1)
      if not parked(sm, params):
        return None
      payload, _ = await io
      result = json.loads(payload) if payload else {}
      if child.returncode or 'reports' not in result:
        if result.get('error') == 'gpu_in_use':
          self.phase = 'waiting_gpu'
          return None
        raise ValueError(result.get('error', 'worker_failed'))
      return result
    finally:
      if child.returncode is None:
        with suppress(ProcessLookupError):
          child.kill()
      await child.wait()
      await io

  async def run(self, app):
    try:
      from openpilot.cereal import messaging

      sm = messaging.SubMaster(['deviceState', 'pandaStates'])
      job = self.data['pending']
      while True:
        self.phase = 'waiting_park'
        if parked(sm, app['params']):
          use_gpu = await asyncio.to_thread(powered)
          if parked(sm, app['params']):
            self.phase = 'learning'
            inputs = await asyncio.to_thread(recorded_inputs, job)
            inputs['backend'] = 'AMD' if use_gpu else 'CPU'
            if not parked(sm, app['params']):
              continue
            result = await self.work(inputs, sm, app['params'])
            if result is not None:
              self.save(pending=None, error=None, last={**result, 'trainingRoutes': job['trainingRoutes'], 'testRoute': job['testRoute']})
              self.phase = 'complete'
              return
        await asyncio.sleep(3)
    except Exception as exc:
      self.phase = 'failed'
      self.save(pending=None, error=str(exc)[:200] or 'worker_failed')

  async def stop(self):
    if self.task is not None:
      self.task.cancel()
      with suppress(asyncio.CancelledError):
        await self.task
      self.task = None


def register(app):
  job = ReplayJob(CARROT_STATE_DIR)

  async def startup(app):
    if job.path.is_file():
      try:
        state = json.loads(job.path.read_text())
        if not isinstance(state, dict):
          raise ValueError('unreadable_profile')
        job.data = state
        job.phase = 'failed' if job.data.get('error') else 'complete' if job.data.get('last') else 'idle'
      except (ValueError, OSError):
        job.phase = 'failed'
        job.data = {'error': 'unreadable_profile'}
    job.start(app)
    job.start_online(app)

  async def cleanup(_app):
    await job.stop()
    await job.stop_online()

  async def status(_request):
    return web.json_response(job.snapshot(), headers={'Cache-Control': 'no-store'})

  async def change(request):
    if request.headers.get('Origin') != f'{request.scheme}://{request.host}' or request.content_type != 'application/json':
      raise web.HTTPForbidden()
    raw = await request.content.read(4097)
    try:
      body = json.loads(raw)
      if len(raw) > 4096 or not isinstance(body, dict):
        raise ValueError('invalid_request')
      async with job.lock:
        if set(body) == {'learnOnroad'} and type(body['learnOnroad']) is bool:
          job.save(learnOnroad=body['learnOnroad'])
          if body['learnOnroad']:
            job.start_online(app)
          else:
            await job.stop_online()
        elif body == {'cancel': True}:
          await job.stop()
          job.save(pending=None, error=None)
          job.phase = 'idle'
        else:
          if job.data.get('pending'):
            raise ValueError('already_queued')
          planned = await asyncio.to_thread(lambda: plan_job(body, build_routes()))
          job.save(pending=planned, error=None)
          job.start(app)
      return await status(request)
    except (ValueError, UnicodeError) as exc:
      return web.json_response({'error': str(exc)}, status=409)

  app.on_startup.append(startup)
  app.on_cleanup.append(cleanup)
  app.router.add_get('/api/dashcam/driver-preference', status)
  app.router.add_post('/api/dashcam/driver-preference', change)
