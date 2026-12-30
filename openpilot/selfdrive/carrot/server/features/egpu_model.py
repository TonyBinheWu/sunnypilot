from __future__ import annotations

import asyncio
import heapq
import json
import os
import time
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aiohttp import web
from openpilot.common import sunny_models
from openpilot.common.egpu_diagnostics import LOW_VOLTAGE, usb_link_diagnostics, watchdog_reason
from openpilot.common.jetlink_status import diagnostics as jetlink_diagnostics
from openpilot.common.egpu_recovery_status import read_status as read_egpu_recovery

from openpilot.selfdrive.modeld.big_model import active_manifest, active_model_compiled, active_model_path, model_cache_dir
from openpilot.selfdrive.modeld.big_model_status import read_big_model_status, write_big_model_status
from openpilot.selfdrive.modeld.egpu_worker_progress import current_failure, saved_failure
from openpilot.selfdrive.modeld.egpu_rejection import rejection_status, request_retry

from ..services.params import HAS_PARAMS, Params
from .. import driving_models


def _params_bool(params: Any, key: str) -> bool:
  try:
    return bool(params.get_bool(key))
  except Exception:
    return False


def _lat2v_card() -> bool:
  return sunny_models.key_for(True, True) in sunny_models.ALPAMAYO_MODELS and not sunny_models.internal_primary(True)


def _lat2v_attempt_status(state, latest, failure):
  if not latest:
    return state, None
  error = (failure or {}).get('supervisor-error') or (failure or {}).get('worker-error') or {}
  ended = error.get('time_ns')
  same = bool(failure and latest['started_ns'] == failure['started_ns'])
  consecutive = type(ended) is int and 0 <= latest['started_ns'] - ended < 60_000_000_000
  if state == 'lat2v_warming':
    if same:
      state = 'lat2v_unavailable'
    elif latest['warmup_completed']:
      state = 'lat2v_waiting_plan'
    elif consecutive:
      state = 'lat2v_retrying'
  if state in ('lat2v_unavailable', 'lat2v_retrying') and (same or consecutive):
    detail = str(error.get('detail', ''))
    if error.get('type') == 'ResourceShortage' and error.get('resource') in ('system_ram', 'recording_disk'):
      return state, error['resource']
    if detail == 'Shadow resource reserve reached':
      return state, 'ram_or_disk'
    if error.get('type') != 'WorkerStopped':
      return state, None
    kind, _, condition = detail.partition(': ')
    if kind == 'Small-model health stopped inference':
      return state, 'modelV2'
    if kind == 'Device health stopped inference':
      for source in ('deviceState thermalStatus', 'deviceState', 'roadCameraState', 'wideRoadCameraState', 'health monitor'):
        if condition == source or condition.startswith((source + ' ', source + '=')):
          return state, source
      return state, 'unspecified'  # Older supervisors recorded only the combined health check.
  return state, None


def build_status_payload(params: Any | None = None) -> dict[str, Any]:
  params = params if params is not None else (Params() if HAS_PARAMS and Params is not None else None)
  hardware_seen = _params_bool(params, "UsbGpuHardwareSeen") if params is not None else False
  if not hardware_seen:
    return {"ok": True, "available": False}

  if _lat2v_card():
    key = sunny_models.key_for(True, True) or sunny_models.LAT2V
    compiled = sunny_models.lat2v_ready(key)
    name = sunny_models.EDGE_NAMES.get(key, sunny_models.LAT2V_NAME)
    active = compiled and _params_bool(params, 'UsbGpuActive') and not _params_bool(params, 'UsbGpuLoading')
    waiting = _params_bool(params, 'Lat2vWaitingDisengaged')
    failed = _params_bool(params, 'UsbGpuStartupFailed')
    state = ('installed' if active else 'lat2v_unavailable' if failed and compiled else 'lat2v_prepare' if not compiled else
             'waiting_disengaged' if waiting else
             'lat2v_warming' if _params_bool(params, 'UsbGpuLoading') else 'installed')
    health_stop = None
    gpu_stage = None
    shadow_only = compiled and not active and sunny_models.edge_shadow_only(key)
    if shadow_only or state in ('lat2v_warming', 'lat2v_unavailable'):
      from openpilot.common.big_model_catalog import boot_id
      from openpilot.selfdrive.alpamayo.install import ROOT
      latest, failure = lat2v_attempt_history(ROOT/'output', boot_id())
      if shadow_only and state == 'installed':
        # Shadow mode does not publish plans. Expose this boot's stop reason separately.
        if latest and failure and latest['started_ns'] == failure['started_ns']:
          _, health_stop = _lat2v_attempt_status('lat2v_unavailable', latest, failure)
      else:
        state, health_stop = _lat2v_attempt_status(state, latest, failure)
      if latest:
        gpu_stage = latest.get('gpu_startup', {}).get('stage')
    return dict(ok=True, available=True, display_name=name, model_id=sunny_models.LAT2V, selection_id=key,
                state=state, last_health_stop=health_stop, gpu_stage=gpu_stage, shadow_only=shadow_only,
                compiled=compiled, active=active, can_restart=False, engaged=_params_bool(params, 'IsEngaged'),
                error_code=None, recovery={}, rejection={})

  # A sunnypilot graph has its own selection and cache. The legacy manifest
  # may still name the Jetson preset, even while the USB worker is running.
  boot_key = sunny_models.key_for(True, True)
  if boot_key and boot_key not in sunny_models.ALPAMAYO_MODELS:
    entry = sunny_models.catalog()[boot_key]
    source_key = entry.get('source_key', boot_key)
    installed = sunny_models.model_file(boot_key).is_file()
    failed = sunny_models.failed_key(True) == boot_key or (
      not sunny_models.internal_primary(True) and _params_bool(params, 'UsbGpuStartupFailed'))
    error_code = 'model_missing' if not installed else 'runtime' if failed else None
    state = 'error' if error_code else 'gpu_warming' if _params_bool(params, 'UsbGpuLoading') else 'installed'
    waiting = read_egpu_recovery() if state == 'installed' or error_code == 'runtime' else {}
    report = sunny_models.failure_info(boot_key) if error_code == 'runtime' else {}
    if waiting.get('reason') == 'park' or waiting.get('reason') == 'power' and error_code is None:
      # After a failure the model loads again in Park by itself. The cause stays in the report.
      state, error_code = 'waiting_power' if waiting['reason'] == 'power' else 'waiting_park', None
    if boot_key == sunny_models.ETCW:
      boot = sunny_models.prefs(True)
      if boot.get('drive_big') == boot_key and boot.get('big') in sunny_models.ALPAMAYO_MODELS:
        report['fallback_for'] = boot['big']
    if 'failure_stage' in report:
      report['sha256'] = entry['sha256']
    return dict(ok=True, available=True, model_id=source_key, model_catalog='comma.ai' if boot_key in sunny_models.op10.MODELS else 'sunnypilot',
                display_name=entry['name'], selection_id=boot_key,
                state=state, compiled=installed, active=False, can_restart=False, engaged=_params_bool(params, 'IsEngaged'),
                error_code=error_code, recovery={}, rejection={},
                **report)

  status = read_big_model_status(model_cache_dir()) or {}
  manifest = active_manifest()
  # Status describes the model being updated; active_manifest can still refer
  # to the previous model until the new download passes verification.
  same_model = manifest is not None and (not status or status.get("sha256") == manifest.sha256)
  phase = status.get("state")
  updating = phase in {"checking", "downloading", "verifying", "compiling", "error", "waiting_for_network", "installing"}
  try:
    compiled = active_model_compiled() if same_model and not updating else False
  except Exception:
    compiled = False
  if updating:
    state = phase
  elif compiled:
    state = "installed" if phase == "installed" else "compiled"
  elif same_model:
    state = "waiting_for_ignition" if phase == "waiting_for_ignition" else "ready"
  else:
    state = "checking"
  fallback_size = manifest.size if same_model else 0
  downloaded = int(status.get("downloaded_bytes", fallback_size))
  total = int(status.get("total_bytes", fallback_size))
  progress = round(min(100.0, max(0.0, downloaded * 100.0 / total)), 1) if total > 0 else None
  engaged = _params_bool(params, "IsEngaged") if params is not None else False
  active = (_params_bool(params, "UsbGpuActive") and not _params_bool(params, "UsbGpuLoading")) if params is not None else False
  if (compiled and _params_bool(params, 'UsbGpuLoading') and _params_bool(params, 'UsbGpuPresent')
      and _params_bool(params, 'IsOnroad') and not sunny_models.key_for(True, True)
      and not sunny_models.internal_primary(True)):
    state = 'gpu_warming'
  error_code, detail = status.get('error_code'), status.get('detail')
  blocked = manifest is not None and (model_cache_dir() / 'precompiled' / manifest.sha256 / 'rejected').exists()
  rejection = rejection_status(model_cache_dir() / 'precompiled' / manifest.sha256) if same_model else {'blocked': False}
  if same_model and params is not None and _params_bool(params, 'UsbGpuStartupFailed') and not active:
    failure = current_failure(model_cache_dir(), manifest.sha256)
    state, error_code = 'error', failure.get('error_code', 'runtime')
    worker = failure.get('worker') or {}
    stage = worker.get('stage')
    detail = f'Last worker stage: {stage}' if isinstance(stage, str) else None

  recovery = read_egpu_recovery() if same_model and not active else {}
  if recovery and recovery.get('model_sha256', manifest.sha256) != manifest.sha256:
    recovery = {}
  if recovery and recovery['state'] in ('waiting', 'recovering', 'ready'):
    state = 'recovery_ready' if recovery['state'] == 'ready' else 'waiting_power' if recovery.get('reason') == 'power' else 'recovering'
    error_code, detail = None, None
  elif recovery.get('state') == 'stopped':
    state, error_code, detail = 'recovery_stopped', None, None

  if blocked and same_model and not active:
    compiled = False
    state, error_code = 'error', 'rejected'
    detail = rejection.get('error')
  rejection['can_request'] = bool(rejection.get('can_request') and same_model and not active and not engaged and
                                 params is not None and _params_bool(params, 'IsOffroad') and
                                 not _params_bool(params, 'IsOnroad') and not _params_bool(params, 'UsbGpuLoading') and
                                 phase not in {'checking', 'downloading', 'verifying', 'compiling', 'installing', 'waiting_for_network'} and
                                 recovery.get('state') not in {'waiting', 'recovering', 'ready'})

  from openpilot.common.big_model_catalog import catalog
  displayed_sha = status.get('sha256') if status else (manifest.sha256 if manifest is not None else None)
  entry = next((row for row in catalog().values() if row['egpu']['sha256'] == displayed_sha), None)
  return {
    "ok": True,
    "available": True,
    "display_name": entry['name'] if entry else None,
    "state": state,
    "model_id": status.get("model_id") if status else (manifest.model_id if manifest is not None else None),
    "sha256": status.get("sha256") if status else (manifest.sha256 if manifest is not None else None),
    "downloaded_bytes": downloaded,
    "total_bytes": total,
    "progress": progress,
    "detail": detail,
    "error_code": error_code,
    "retry_count": status.get("retry_count", 0),
    "retry_in_seconds": status.get("retry_in_seconds", 0),
    "active": active,
    "recovery": recovery,
    "rejection": rejection,
    "started_at": status.get("started_at"),
    "updated_at": status.get("updated_at"),
    "compiled": compiled,
    "engaged": engaged,
    "can_restart": not blocked and error_code != 'rejected' and not recovery and same_model and not compiled and not engaged and state not in {
      "checking", "downloading", "verifying", "compiling", "waiting_for_network", "installing",
    },
  }


def published_status(payload, runtime):
  # This card describes one USB package. A different USB model may be driving.
  digest = payload.get('sha256') or ''
  usb_id = runtime['id'] if runtime and runtime['source'] == 'usbGpu' else ''
  hashed = len(usb_id) in (16, 64) and all(c in '0123456789abcdef' for c in usb_id)
  payload['active'] = bool(usb_id and (usb_id == payload.get('model_id') or (hashed and digest.startswith(usb_id))))
  if payload.get('model_catalog') in ('sunnypilot', 'comma.ai'):
    payload['alternate_source'] = runtime['source'] if runtime and not payload['active'] else None
    if payload['active']:
      payload.update(state='installed', error_code=None)
  if payload['active'] and usb_id == sunny_models.LAT2V:
    payload.update(state='installed', error_code=None, last_health_stop=None, gpu_stage=None)
    if payload.get('selection_id') in sunny_models.EDGE_MODELS:
      return {**runtime, 'name': sunny_models.EDGE_NAMES[payload['selection_id']]}
  if hashed:
    if digest.startswith(usb_id) and payload.get('display_name'):
      return {**runtime, 'name': payload['display_name']}
    from openpilot.common.big_model_catalog import catalog
    matches = {entry['name'] for entry in catalog().values() if entry['egpu']['sha256'].startswith(usb_id)}
    if len(matches) == 1:
      return {**runtime, 'name': matches.pop()}
  return runtime


def connection_state(payload, params, runtime):
  """While driving, say why the selected eGPU is not in use: low vehicle voltage, not found, USB 2.0 only, or found without stable power."""
  from openpilot.common.chestnut_usb import get_usbgpu_devices
  if (payload.get('active') or params is None or not _params_bool(params, 'IsOnroad') or sunny_models.internal_primary(True) or
      (runtime or {}).get('source') == 'jetlink'):
    return
  stopped = payload.get('state') == 'error' and payload.get('error_code') == 'runtime'
  if not stopped and payload.get('state') not in ('installed', 'compiled', 'waiting_power'):
    return
  # Off until modeld sees the supply recover in Park (egpu_voltage_recovery), or the device restarts.
  if watchdog_reason() in LOW_VOLTAGE:
    payload.update(state='low_voltage', error_code=None)
    return
  if stopped:
    return
  devices = get_usbgpu_devices()  # sysfs only: never competes with the GPU worker for the bridge
  if not devices:
    payload['state'] = 'not_detected'
  elif max(device.speed_mbps for device in devices) < 5000:
    payload['state'] = 'slow_usb'


async def api_status(request: web.Request) -> web.Response:
  from openpilot.selfdrive.modeld.model_library import status
  library, selector = await asyncio.gather(asyncio.to_thread(status),
                                          asyncio.to_thread(driving_models.selection_status, driving_models.device_params()))
  selector['job'] = request.app[driving_models.PREPARATION].job
  payload = await asyncio.to_thread(build_status_payload)
  selector['runtime'] = published_status(payload, request.app[driving_models.PUBLISHED_MODEL].read(selector['offroad']))
  await asyncio.to_thread(connection_state, payload, driving_models.device_params(), selector['runtime'])
  if payload.get('model_catalog') in ('sunnypilot', 'comma.ai') and payload.get('error_code') == 'model_missing':
    selector['missing_large_model'] = selector['boot']['large']
  return web.json_response({**payload, 'jetlink': jetlink_diagnostics(),
                            'library': {**library, 'selector': selector}}, headers={'Cache-Control': 'no-store'})


async def api_diagnostics(request: web.Request) -> web.Response:
  from openpilot.system.hardware.usbgpu import get_usbgpu_device
  requested_sha = request.query.get('sha256')
  # Older cockpits use the unqualified URL even for the lat2v card.
  if requested_sha is None and _lat2v_card():
    return await api_lat2v_diagnostics(request)
  boot_key = sunny_models.key_for(True, True)
  entry = sunny_models.catalog().get(boot_key) if boot_key and boot_key not in sunny_models.ALPAMAYO_MODELS else None
  if entry and requested_sha in (None, entry['sha256']):
    failure = sunny_models.failure_info(boot_key)
    if sunny_models.failed_key(True) == boot_key:
      failure.update(error_code='runtime', boot_scope='current')
    manifest = None
  else:
    entry = None
    manifest = active_manifest()
    failure = saved_failure(model_cache_dir(), manifest.sha256) if manifest and requested_sha in (None, manifest.sha256) else {}
  if not failure:
    return web.json_response({'ok': False, 'error': 'No matching saved eGPU failure report.'}, status=404, headers={'Cache-Control': 'no-store'})
  bridge = await asyncio.to_thread(get_usbgpu_device)
  usb_link = await asyncio.to_thread(usb_link_diagnostics, getattr(bridge, 'sysfs_name', ''))
  parked = driving_models.offroad(driving_models.device_params())
  current_action = request.app[driving_models.PUBLISHED_MODEL].read(parked)
  model = (dict(model_id=entry.get('source_key', boot_key), selection_id=boot_key, sha256=entry['sha256']) if entry else
           dict(model_id=manifest.model_id, sha256=manifest.sha256))
  return web.json_response({**model, 'failure': failure,
                            'exported_at': datetime.now(UTC).isoformat(), 'bridge_mbps': bridge.speed_mbps if bridge else None,
                            'usb_link': usb_link, 'offroad': parked, 'current_action': current_action},
                           headers={'Cache-Control': 'no-store',
                                    'Content-Disposition': 'attachment; filename="egpu-diagnostics.json"'})


def lat2v_attempt_history(output, boot, *, include_previous_boot=False):
  """Keep the newest attempt and the last recorded exception separate across supervisor restarts."""
  def read_attempt(started, folder):
    result = {'started_ns': started, 'warmup_completed': (folder/'ready.json').is_file()}
    for key in ('worker-error', 'supervisor-error', 'unavailable', 'gpu-startup'):
      try:
        with (folder/(key+'.json')).open('rb') as f:
          item = json.loads(f.read(4097))
        if not isinstance(item, dict):
          continue
        if key == 'gpu-startup':
          if item.get('stage') in ('loading_adapter', 'preparing_inputs', 'opening_device', 'device_verified',
                                    'uploading_weights', 'verifying_weights', 'packing_weights', 'weights_verified'):
            result['gpu_startup'] = {k: item[k] for k in ('stage', 'time_ns', 'arch', 'vram_bytes', 'nominal_vram_bytes', 'weights_sha256') if k in item}
        else:
          result[key] = {k: item[k] for k in ('type', 'detail', 'time_ns', 'reason', 'rejected_ns',
                                              'resource', 'available_bytes', 'required_bytes') if k in item}
      except (OSError, ValueError):
        pass
    return result

  def attempts(entries, current):
    for entry in entries:
      prefix, _, suffix = entry.name.rpartition('-')
      if (prefix == boot) != current or not suffix.isascii() or not suffix.isdecimal() or len(suffix) > 20:
        continue
      try:
        if entry.is_dir(follow_symlinks=False):
          started = int(suffix)
          yield (started if current else entry.stat(follow_symlinks=False).st_mtime_ns, started, Path(entry.path))
      except OSError:
        continue  # Concurrent session pruning.

  latest = None
  try:
    for current in ((True, False) if include_previous_boot else (True,)):
      with os.scandir(output) as entries:
        # Polling only needs consecutive attempts. On an explicit download search all retained sessions.
        candidates = attempts(entries, current)
        newest = sorted(candidates, reverse=True) if include_previous_boot else heapq.nlargest(8, candidates)
      for _, started, folder in newest:
        attempt = read_attempt(started, folder)
        if current and latest is None:
          latest = attempt
        if 'worker-error' in attempt or 'supervisor-error' in attempt:
          return latest, {**attempt, 'same_boot': current}
  except OSError:
    pass  # The supervisor can prune old attempts during a read.
  return latest, None


def lat2v_process_snapshot(parked):
  try:
    from openpilot.cereal import messaging
  except ImportError:
    return None, None
  try:
    model_sock = messaging.sub_sock('modelV2', conflate=True, timeout=150) if not parked else None
    sock = messaging.sub_sock('managerState', conflate=True, timeout=1200)
    event = messaging.recv_one(sock)
    model = messaging.recv_one(model_sock) if model_sock is not None else None
    now = time.monotonic_ns()
    action = driving_models.action_identity(model) if model is not None and 0 <= now-model.logMonoTime < 1_000_000_000 else None
    if event is not None and event.valid and 0 <= now-event.logMonoTime < 2_000_000_000:
      processes = event.managerState.processes
      return {'sample_ns': event.logMonoTime,
              'not_running': [{'name': p.name, 'exit_code': p.exitCode} for p in processes if p.shouldBeRunning and not p.running],
              'lat2v': next(({'running': p.running, 'expected': p.shouldBeRunning} for p in processes if p.name == 'alpamayod'), None)}, action
    return None, action
  except (messaging.IpcError, OSError, RuntimeError):
    pass
  return None, None


def recent_process_exits(root):
  """Minimal saved manager exit records, including after ignition off. Exclude tmux and device identifiers."""
  exits = []
  for path in root.glob('*.json'):
    try:
      with path.open('rb') as f:
        event = json.loads(f.read(16385))['event']
      if isinstance(event['name'], str) and type(event['exitcode']) is int and isinstance(event['time'], (int, float)):
        exits.append({'name': event['name'], 'exit_code': event['exitcode'], 'unix_time': event['time']})
    except (OSError, KeyError, ValueError, TypeError):
      continue
  return sorted(exits, key=lambda e: e['unix_time'], reverse=True)[:5]


async def api_lat2v_diagnostics(request: web.Request) -> web.Response:
  from openpilot.common.big_model_catalog import boot_id, read_json
  from openpilot.selfdrive.alpamayo import install
  from openpilot.system.hardware.usbgpu import get_usbgpu_device

  def snapshot():
    from openpilot.system.manager.process_crash import REPORT_DIR
    selector = driving_models.selection_status(driving_models.device_params())
    bridge = get_usbgpu_device()
    replayed = install.replay_passed()
    preparation = read_json(install.STATUS) or {}
    replay_power = None
    if preparation.get('step') == 'waiting_egpu' and 'voltage_mv' in preparation:
      replay_power = {key: preparation.get(key) for key in ('time', 'voltage_mv', 'current_ma', 'power_fault')}
    manager, action = lat2v_process_snapshot(selector['offroad'])
    latest, failure = lat2v_attempt_history(install.ROOT/'output', boot_id(), include_previous_boot=True)
    key = selector['boot'].get('large')
    edge = key in sunny_models.EDGE_MODELS
    return {'model_id': key if edge else 'lat2v', 'boot': selector['boot'], 'next': selector['next'], 'offroad': selector['offroad'],
            'park_block': selector['lat2v_park_block'], 'installation': selector['lat2v_install'],
            'package_complete': install.complete(), 'gpu_replay_passed': replayed,
            'package_ready': sunny_models.lat2v_ready(key) if edge else install.ready(), 'last_worker_attempt': latest, 'last_failed_worker_attempt': failure,
            'manager': manager, 'current_action': action, 'parked_replay_power': replay_power,
            'recent_process_exits': recent_process_exits(Path(REPORT_DIR)),
            'bridge_mbps': bridge.speed_mbps if bridge else None,
            'usb_link': usb_link_diagnostics(getattr(bridge, 'sysfs_name', '')),
            'replay': read_json(install.ROOT/'replay-result.json') if replayed else None}

  data = await asyncio.to_thread(snapshot)
  return web.json_response(data, headers={'Cache-Control': 'no-store',
                                         'Content-Disposition': 'attachment; filename="lat2v-diagnostics.json"'})


async def api_retry_verification(request: web.Request) -> web.Response:
  """Queue verification after reboot; do not unblock a running session."""
  if not HAS_PARAMS or Params is None:
    return web.json_response({'ok': False, 'error': 'params unavailable'}, status=503)
  try:
    body = await request.json()
    manifest = active_manifest()
    if not isinstance(body, dict) or set(body) != {'sha256'} or manifest is None or body['sha256'] != manifest.sha256:
      raise ValueError('model changed; refresh before requesting verification')
    params = Params()
    status = build_status_payload(params)
    if not status.get('rejection', {}).get('can_request'):
      raise ValueError('turn ignition off and wait for offroad; matching blocked-model diagnostics are required')
    # No await between the fresh gate and the small request write. The actual
    # rejection is retained even if ignition changes immediately afterwards.
    request_retry(model_cache_dir() / 'precompiled' / manifest.sha256)
    return web.json_response({'ok': True, 'reboot_required': True})
  except (OSError, ValueError, KeyError, TypeError) as exc:
    return web.json_response({'ok': False, 'error': str(exc)}, status=409)


async def api_compile_restart(_request: web.Request) -> web.Response:
  if not HAS_PARAMS or Params is None:
    return web.json_response({"ok": False, "error": "params unavailable"}, status=500)

  params = Params()
  payload = build_status_payload(params)
  if not payload.get("available"):
    return web.json_response({"ok": False, "error": "eGPU has never been connected"}, status=404)
  if payload.get("engaged"):
    return web.json_response({"ok": False, "error": "disengage openpilot and park before restarting"}, status=409)
  from openpilot.common.restart_guard import restart_block
  if await asyncio.to_thread(restart_block):
    return web.json_response({"ok": False, "error": "disengage openpilot and park before restarting"}, status=409)
  if not payload.get("can_restart"):
    return web.json_response({"ok": False, "error": "model is not ready for compilation", "state": payload.get("state")}, status=409)

  from openpilot.selfdrive.modeld.helpers import usbgpu_present

  if not usbgpu_present():
    return web.json_response({"ok": False, "error": "turn ignition on and wait for eGPU power"}, status=409)

  manifest = active_manifest()
  if manifest is None or active_model_path() is None:
    return web.json_response({"ok": False, "error": "verified model is unavailable"}, status=409)
  write_big_model_status(model_cache_dir(), "waiting_for_ignition", model_id=manifest.model_id,
                         sha256=manifest.sha256, downloaded_bytes=manifest.size, total_bytes=manifest.size,
                         detail="restart requested; compilation will begin during boot")
  params.put_bool("DoReboot", True)
  return web.json_response({"ok": True, "reboot_requested": True})


async def api_library(request: web.Request) -> web.Response:
  from openpilot.common import big_model_catalog as catalog
  from openpilot.selfdrive.modeld import model_library as library
  try:
    body = await request.json()
    if not isinstance(body, dict) or set(body) != {'action', 'model'}:
      raise ValueError('invalid model action')
    action, key = body['action'], body['model']
    if action != 'select' or not isinstance(key, str) or key not in catalog.available():
      raise ValueError('unknown model action')
    from openpilot.common.sunny_models import cancel_lat2v_request, choice_lock
    def select_legacy_preset():
      with choice_lock():
        catalog.select(key)
        cancel_lat2v_request()
    await asyncio.to_thread(select_legacy_preset)
    return web.json_response({'ok': True, 'library': await asyncio.to_thread(library.status)})
  except (ValueError, OSError) as exc:
    return web.json_response({'ok': False, 'error': str(exc)}, status=409)


def maintain_library_once():
  from openpilot.selfdrive.modeld.model_library import reconcile_retired
  if HAS_PARAMS and Params is not None:
    return reconcile_retired(Params())
  return []


async def library_maintenance(app):
  async def run():
    while True:
      try:
        await asyncio.to_thread(maintain_library_once)
      except (OSError, ValueError):
        pass  # retry on the next offroad pass
      await asyncio.sleep(30)
  task = asyncio.create_task(run())
  try:
    yield
  finally:
    task.cancel()
    with suppress(asyncio.CancelledError):
      await task


def register(app: web.Application) -> None:
  driving_models.register(app)
  app.cleanup_ctx.append(library_maintenance)
  app.router.add_get("/api/egpu/model", api_status)
  app.router.add_post("/api/egpu/model/library", api_library)
  app.router.add_get("/api/egpu/model/diagnostics", api_diagnostics)
  app.router.add_get("/api/egpu/model/lat2v/diagnostics", api_lat2v_diagnostics)
  app.router.add_post("/api/egpu/model/retry-verification", api_retry_verification)
  app.router.add_post("/api/egpu/model/compile-restart", api_compile_restart)
