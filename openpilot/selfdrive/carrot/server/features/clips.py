"""Clips saved from the cockpit: the last minutes and the next one of the road video the device records anyway.

Only copies of the small qcamera files are kept, so nothing is encoded and saved clips outlive the recordings.
"""
import asyncio
import json
import os
import re
import shutil
import time

from aiohttp import web

from ..config import CARROT_DATA_DIR
from .dashcam import catalog
from .dashcam.ffmpeg import browser_video
from .dashcam.paths import route_name, segment_index

CLIPS_DIR = os.path.join(CARROT_DATA_DIR, "clips")
BEFORE, AFTER = 180., 60.  # s
MINUTE = catalog.DASHCAM_SEGMENT_SECONDS
MAX_CLIPS = 60
GIVE_UP = 300.  # s after the press, then the clip is what there is
SETTLE = 15.  # s without a new segment after the last one closed: the drive is over
CLIP_ID = re.compile(r"\d{13}")
PART = re.compile(r"(\d{1,5})\.(mp4|ts)")


def _recording() -> str | None:
  """The segment being written now. The logger removes its lock file when a segment is closed."""
  try:
    names = [e.name for e in os.scandir(catalog.DASHCAM_ROOT) if "--" in e.name and e.is_dir(follow_symlinks=False)]
  except OSError:
    return None
  newest = max(names, key=catalog.segment_creation_key, default=None)
  return newest if newest and _locked(newest) else None


def _locked(segment: str) -> bool:
  try:
    return any(n.endswith(".lock") for n in os.listdir(os.path.join(catalog.DASHCAM_ROOT, segment)))
  except OSError:
    return False


def _write(clip: dict) -> None:
  path = os.path.join(CLIPS_DIR, clip["id"], "clip.json")
  with open(path + ".tmp", "w", encoding="utf-8") as f:
    json.dump(clip, f)
  os.replace(path + ".tmp", path)


def _read(clip_id: str) -> dict | None:
  try:
    with open(os.path.join(CLIPS_DIR, clip_id, "clip.json"), encoding="utf-8") as f:
      clip = json.load(f)
    return clip if clip["id"] == clip_id else None
  except (OSError, ValueError, KeyError, TypeError):
    return None


def clips() -> list[dict]:
  try:
    names = sorted((n for n in os.listdir(CLIPS_DIR) if CLIP_ID.fullmatch(n)), reverse=True)
  except OSError:
    return []
  return [c for c in map(_read, names) if c]


def mark(now: float | None = None) -> dict:
  """Remember the place in the recording. The minutes are copied when the logger has closed them."""
  now = time.time() if now is None else now
  saved = clips()
  if saved and saved[0]["state"] == "saving" and 0 <= now - saved[0]["time"] < 3:
    return saved[0]  # a double tap
  if len(saved) >= MAX_CLIPS:
    raise web.HTTPConflict(text="full")
  segment = _recording()
  if segment is None:
    raise web.HTTPConflict(text="not recording")
  # Files are only added to the folder when a segment begins, its time is the start of the minute
  try:
    offset = min(max(now - os.stat(os.path.join(catalog.DASHCAM_ROOT, segment)).st_mtime, 0.), MINUTE)
  except OSError as error:
    raise web.HTTPConflict(text="not recording") from error
  at = segment_index(segment) * MINUTE + offset
  begin, end = max(0., at - BEFORE), at + AFTER
  clip = {"id": f"{int(now * 1000):013d}", "time": now, "state": "saving", "route": route_name(segment),
          "begin": begin, "end": end, "at": at, "parts": []}
  os.makedirs(os.path.join(CLIPS_DIR, clip["id"]), exist_ok=True)
  _write(clip)
  return clip


def collect(clip: dict, now: float | None = None) -> dict:
  """Copy the closed minutes of a clip. Called again until its state is no longer 'saving'."""
  now = time.time() if now is None else now
  have = {p["minute"] for p in clip["parts"]}
  wanted = range(int(clip["begin"] // MINUTE), int(clip["end"] // MINUTE) + 1)
  waiting = False
  for minute in wanted:
    segment = f"{clip['route']}--{minute}"
    folder = os.path.join(catalog.DASHCAM_ROOT, segment)
    if minute in have:
      continue
    if not os.path.isdir(folder):
      previous = os.path.join(catalog.DASHCAM_ROOT, f"{clip['route']}--{minute - 1}")
      try:
        # The next minute may still begin, unless the drive ended
        waiting |= minute * MINUTE > clip["at"] and (_locked(os.path.basename(previous)) or now - os.stat(previous).st_mtime < SETTLE)
      except OSError:
        pass
      continue
    if _locked(segment):
      waiting = True
      continue
    try:
      source, _ = browser_video(segment)
      name = f"{minute}{os.path.splitext(source)[1]}"
      target = os.path.join(CLIPS_DIR, clip["id"], name)
      shutil.copyfile(source, target + ".tmp")
      os.replace(target + ".tmp", target)
      clip["parts"].append({"minute": minute, "file": name, "size": os.path.getsize(target)})
    except (OSError, web.HTTPException):
      waiting = True  # tried again until the time is over
  clip["parts"].sort(key=lambda p: p["minute"])
  if not waiting or not 0 <= now - clip["time"] < GIVE_UP:
    clip["state"] = "ready" if clip["parts"] else "failed"
  if os.path.isdir(os.path.join(CLIPS_DIR, clip["id"])):  # not deleted meanwhile
    _write(clip)
  return clip


def view(clip: dict) -> dict:
  """Where each part begins and ends inside its file, in seconds."""
  parts = [{"url": f"/api/clips/{clip['id']}/{p['file']}", "size": p["size"],
            "from": max(0., clip["begin"] - p["minute"] * MINUTE),
            "to": min(float(MINUTE), clip["end"] - p["minute"] * MINUTE)} for p in clip["parts"]]
  parts = [p for p in parts if p["to"] - p["from"] > .5]
  return {"id": clip["id"], "time": clip["time"], "state": clip["state"], "parts": parts,
          "seconds": round(sum(p["to"] - p["from"] for p in parts))}


async def _finish(app: web.Application) -> None:
  while True:
    pending = [c for c in await asyncio.to_thread(clips) if c["state"] == "saving"]
    if not pending:
      return
    for clip in pending:
      try:
        await asyncio.to_thread(collect, clip)
      except OSError:
        pass  # e.g. a full disk, the clip ends as failed or shorter when its time is over
    await asyncio.sleep(5)


def _start(app: web.Application) -> None:
  task = app["clips"].get("task")
  if task is None or task.done():
    app["clips"]["task"] = asyncio.create_task(_finish(app))


async def _resume(app: web.Application) -> None:
  _start(app)


async def _stop(app: web.Application) -> None:
  task = app["clips"].get("task")
  if task:
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def api_list(request: web.Request) -> web.Response:
  return web.json_response({"ok": True, "clips": [view(c) for c in await asyncio.to_thread(clips)]})


async def api_mark(request: web.Request) -> web.Response:
  try:
    clip = await asyncio.to_thread(mark)
  except web.HTTPConflict as error:
    return web.json_response({"ok": False, "error": error.text}, status=409)
  except OSError:
    return web.json_response({"ok": False, "error": "storage"}, status=507)
  _start(request.app)
  return web.json_response({"ok": True, "clip": view(clip)})


async def api_file(request: web.Request) -> web.StreamResponse:
  clip_id, name = request.match_info["clip"], request.match_info["name"]
  if not CLIP_ID.fullmatch(clip_id) or not PART.fullmatch(name):
    raise web.HTTPNotFound()
  path = os.path.join(CLIPS_DIR, clip_id, name)
  if not os.path.isfile(path):
    raise web.HTTPNotFound()
  headers = {"Content-Type": "video/mp4" if name.endswith(".mp4") else "video/mp2t", "Cache-Control": "private, max-age=3600"}
  if request.query.get("download"):
    headers["Content-Disposition"] = f'attachment; filename="clip-{clip_id}-{name}"'
  return web.FileResponse(path, headers=headers)


async def api_delete(request: web.Request) -> web.Response:
  clip_id = request.match_info["clip"]
  if not CLIP_ID.fullmatch(clip_id) or not await asyncio.to_thread(_read, clip_id):
    raise web.HTTPNotFound()
  await asyncio.to_thread(shutil.rmtree, os.path.join(CLIPS_DIR, clip_id))
  return web.json_response({"ok": True})


def register(app: web.Application) -> None:
  app["clips"] = {}
  app.on_startup.append(_resume)
  app.on_cleanup.append(_stop)
  app.router.add_get("/api/clips", api_list)
  app.router.add_post("/api/clips", api_mark)
  app.router.add_get("/api/clips/{clip}/{name}", api_file)
  app.router.add_delete("/api/clips/{clip}", api_delete)
