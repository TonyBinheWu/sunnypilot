import asyncio
import os

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.selfdrive.carrot.server.features import clips
from openpilot.selfdrive.carrot.server.features.dashcam import catalog

ROUTE = "0000000d--c4ed939d0d"


@pytest.fixture
def device(tmp_path, monkeypatch):
  monkeypatch.setattr(catalog, "DASHCAM_ROOT", str(tmp_path / "realdata"))
  monkeypatch.setattr(clips, "CLIPS_DIR", str(tmp_path / "clips"))
  monkeypatch.setattr(clips, "browser_video", lambda s: (str(tmp_path / "realdata" / s / "qcamera.ts"), "video/mp2t"))

  def segment(index, start, closed=True, route=ROUTE):
    folder = tmp_path / "realdata" / f"{route}--{index}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "qcamera.ts").write_bytes(b"%d" % index)
    lock = folder / "rlog.lock"
    lock.unlink(missing_ok=True) if closed else lock.touch()
    os.utime(folder, (start, start))
  return segment


def test_clip_has_three_minutes_before_and_one_after(device):
  for i in range(6):
    device(i, 1000 + i * 60)
  device(6, 1360, closed=False)
  clip = clips.mark(1380)
  assert clip["begin"] == 200 and clip["end"] == 440
  clip = clips.collect(clip, 1385)
  assert [p["minute"] for p in clip["parts"]] == [3, 4, 5] and clip["state"] == "saving"
  device(6, 1360)
  device(7, 1420, closed=False)
  assert clips.collect(clip, 1425)["state"] == "saving"
  device(7, 1420)
  clip = clips.collect(clip, 1485)
  assert clip["state"] == "ready"
  shown = clips.view(clips.clips()[0])
  assert [(p["from"], p["to"]) for p in shown["parts"]] == [(20, 60), (0, 60), (0, 60), (0, 60), (0, 20)]
  assert shown["seconds"] == 240


def test_clip_ends_with_the_drive_and_begins_with_it(device):
  device(0, 1000, closed=False)
  clip = clips.mark(1030)
  assert clip["begin"] == 0
  device(0, 1040)
  assert clips.collect(clip, 1045)["state"] == "saving"
  assert clips.collect(clip, 1060)["state"] == "ready"
  assert [p["minute"] for p in clip["parts"]] == [0]


def test_nothing_is_marked_without_a_recording(device):
  with pytest.raises(web.HTTPConflict):
    clips.mark(1000)
  device(0, 1000)
  with pytest.raises(web.HTTPConflict):
    clips.mark(1030)
  assert clips.clips() == []


def test_double_tap_full_store_and_missing_files(device, monkeypatch):
  device(0, 1000, closed=False)
  first = clips.mark(1030)
  assert clips.mark(1031)["id"] == first["id"]
  monkeypatch.setattr(clips, "MAX_CLIPS", 1)
  with pytest.raises(web.HTTPConflict):
    clips.mark(1040)
  monkeypatch.setattr(clips, "browser_video", lambda s: (_ for _ in ()).throw(web.HTTPNotFound()))
  device(0, 1000)
  assert clips.collect(first, 1090)["state"] == "saving"
  assert clips.collect(first, 1400)["state"] == "failed"


def test_api(device):
  async def run():
    app = web.Application()
    clips.register(app)
    async with TestClient(TestServer(app)) as client:
      refused = await client.post("/api/clips")
      assert refused.status == 409 and (await refused.json())["error"] == "not recording"
      now = __import__("time").time()
      device(0, now - 30, closed=False)
      clip = (await (await client.post("/api/clips")).json())["clip"]
      device(0, now - 30)
      clips.collect(clips._read(clip["id"]), now + 60)
      listed = (await (await client.get("/api/clips")).json())["clips"][0]
      assert listed["state"] == "ready"
      part = await client.get(listed["parts"][0]["url"] + "?download=1")
      assert await part.read() == b"0" and "attachment" in part.headers["Content-Disposition"]
      for bad in ("clip.json", "..%2Fclip.json", "0.txt"):
        assert (await client.get(f"/api/clips/{clip['id']}/{bad}")).status == 404
      assert (await client.delete("/api/clips/..")).status in (404, 405)
      assert (await client.delete(f"/api/clips/{clip['id']}")).status == 200
      assert (await (await client.get("/api/clips")).json())["clips"] == []
  asyncio.run(run())
