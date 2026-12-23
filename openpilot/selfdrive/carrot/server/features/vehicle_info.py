"""Vehicle values of the service page."""
import asyncio
from pathlib import Path

from aiohttp import web

from ..config import CARROT_DATA_DIR
from ..services.vehicle_info import VehicleInfo


async def api_info(request):
  from ..services import params
  value = await asyncio.to_thread(request.app['vehicle_info'].snapshot)
  try:
    value['metric'] = params.Params().get_bool('IsMetric')
  except Exception:
    value['metric'] = True
  return web.json_response({'ok': True, **value}, headers={'Cache-Control': 'no-store'})


async def context(app):
  app['vehicle_info'].start()
  try:
    yield
  finally:
    await asyncio.to_thread(app['vehicle_info'].close)


def register(app: web.Application) -> None:
  app['vehicle_info'] = VehicleInfo(Path(CARROT_DATA_DIR) / 'vehicle_distance.json')
  app.cleanup_ctx.append(context)
  app.router.add_get('/api/vehicle/info', api_info)
