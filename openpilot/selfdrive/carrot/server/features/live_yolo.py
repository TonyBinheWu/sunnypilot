"""Read-only display metadata for the road WebRTC stream. Never start inference here."""
import asyncio
import json
import time

from aiohttp import web

from openpilot.selfdrive.ui.onroad import scene_yolo_preview as preview


def road_sample(row, now, boot):
  if not isinstance(row, dict) or row.get('lens') != 'road':
    return None
  frame, stamp, eof = row.get('frame'), row.get('stamp'), row.get('eof')
  if type(frame) is not int or not 0 <= frame <= 0xffffffff or type(eof) is not int or not 0 < eof < 2**63:
    return None
  if type(stamp) not in (float, int) or not now-preview.TTL < stamp <= now or not 0 <= boot-eof*1e-9 < preview.TTL:
    return None
  size, boxes = row.get('imageSize'), row.get('imageBoxes')
  if not isinstance(size, list) or len(size) != 2 or not all(type(x) is int and 0 < x <= 4096 for x in size):
    return None
  if not isinstance(boxes, list) or len(boxes) > 24:
    return None
  for box in boxes:
    if not isinstance(box, list) or len(box) != 5 or box[0] not in preview.LIVE_KINDS:
      return None
    if not all(type(n) is int for n in box[1:]) or not (0 <= box[1] < box[3] <= 10000 and 0 <= box[2] < box[4] <= 10000):
      return None
  remaining = preview.TTL - max(now-stamp, boot-eof*1e-9)
  return {'lens': 'road', 'frame': frame, 'eof': eof, 'size': size, 'boxes': boxes, 'ttl': int(1000*remaining)}


async def live_yolo(request: web.Request) -> web.StreamResponse:
  from openpilot.selfdrive.ui.onroad.scene_occupancy import camera_clock

  response = web.StreamResponse(headers={'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})
  await response.prepare(request)
  previous = None
  heartbeat = 0.
  try:
    while request.transport is not None and not request.transport.is_closing():
      # The producer replaces this small tmpfs file atomically. Only decode new publications.
      try:
        stat = preview.PACKET.stat()
        revision = stat.st_ino, stat.st_mtime_ns
        if revision != previous:
          previous = revision
          with preview.PACKET.open('rb') as stream:
            row = json.loads(stream.read(preview.MAX_PACKET_BYTES))
          sample = road_sample(row, time.monotonic(), camera_clock())
          if sample is not None:
            await response.write(('data: ' + json.dumps(sample, separators=(',', ':')) + '\n\n').encode())
      except (FileNotFoundError, PermissionError, ValueError, RecursionError):
        pass
      if time.monotonic() >= heartbeat:
        await response.write(b': live\n\n')
        heartbeat = time.monotonic()+3
      await asyncio.sleep(.04)
  except ConnectionError:
    pass
  return response
