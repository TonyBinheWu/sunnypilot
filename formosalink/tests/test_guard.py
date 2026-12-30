"""The parked guard with drawn pictures instead of cameras."""
import base64
import io
import json

import pytest

np = pytest.importorskip("numpy")

from openpilot.sunnypilot.formosalink import cameras  # noqa: E402
from openpilot.sunnypilot.formosalink.guard import KEPT, Guard, Motion, Small  # noqa: E402
from openpilot.sunnypilot.formosalink.portal_protocol import guard_event  # noqa: E402


class Frame:
  """An NV12 picture as camerad shares it, with padding after each row."""
  def __init__(self, y, padding=56):
    self.height, self.width = y.shape
    self.stride, self.uv_offset = self.width + padding, (self.width + padding) * (self.height + 8)
    data = np.zeros(self.uv_offset + self.stride * self.height // 2, np.uint8)
    data[:self.stride * self.height].reshape(self.height, self.stride)[:, :self.width] = y
    data[self.uv_offset:] = 128
    self.data = data


dice = np.random.default_rng(3)
PLACE = np.clip(np.kron(dice.integers(40, 200, (30, 48)), np.ones((40, 40))), 0, 255)


def picture(person=None, light=1., noise=3.):
  """person: the left edge of somebody 240 pixels wide."""
  y = PLACE.copy()
  if person is not None:
    y[300:1100, person:person + 240] = 20
  return Small(Frame(np.clip(y * light + dice.normal(0, noise, y.shape), 0, 255).astype(np.uint8)))


def seen(level, pictures):
  motion = Motion(level)
  return [motion.update(p.y) for p in pictures]


def test_the_small_picture_has_no_padding():
  small = picture(noise=0)
  assert (small.width, small.height) == (640, 400) and len(small.data) == 640 * 400 * 3 // 2 and small.uv_offset == 640 * 400
  assert np.abs(small.y[:, 0].astype(int) - PLACE[::3, 0]).max() <= 1 and set(small.data[small.uv_offset:]) == {128}


@pytest.mark.parametrize("level", (1, 2, 3))
def test_somebody_walking_past_is_seen_and_an_empty_place_is_not(level):
  still = [picture() for _ in range(20)]
  assert not any(seen(level, still))
  assert any(seen(level, [*still, *(picture(person=x) for x in range(100, 1300, 200))]))


def test_light_that_changes_everywhere_is_no_movement():
  assert not any(seen(3, [*(picture() for _ in range(10)), *(picture(light=l) for l in (1.3, 1.6, .6, .5, 1., 1.))]))


def test_a_parked_car_beside_becomes_part_of_the_place():
  result = seen(2, [*(picture() for _ in range(10)), *(picture(person=600) for _ in range(200))])
  assert any(result) and not any(result[-20:])


def armed(guard, level=2, now=0.):
  guard.decide(now, level, True, 12.8)
  return guard.decide(now + 100., level, True, 12.8)


def test_when_it_looks(tmp_path):
  guard = Guard(tmp_path)
  assert not guard.decide(0., 0, True, 12.8) and guard.status() == {"level": 0, "state": "off"}
  assert not guard.decide(1., 2, False, 12.8) and guard.status()["state"] == "driving"
  assert not guard.decide(2., 2, True, 12.8) and guard.status()["state"] == "waiting"
  assert guard.decide(70., 2, True, 12.8) and guard.status()["state"] == "armed"
  assert not guard.decide(71., 2, True, 11.5) and not guard.decide(72., 2, True, 12.1) and guard.status()["state"] == "low_power"
  assert guard.decide(73., 2, True, 12.5)
  assert guard.decide(120., 2, True, 12.5) and guard.status()["state"] == "no_camera"
  assert not guard.decide(121., 9, True, 12.5)


def watch(guard, pictures, now=100.):
  found = []
  for i, p in enumerate(pictures):
    event = guard.look(now + i / 2, 1.8e9 + i / 2, "wide-road", p)
    if event:
      found.append(event)
  return found


def jpeg(small):
  from PIL import Image
  out = io.BytesIO()
  Image.fromarray(small.y).save(out, "JPEG", quality=60)
  return out.getvalue()


def test_an_event_has_the_moments_before_and_after(tmp_path):
  pytest.importorskip("PIL")
  guard = Guard(tmp_path)
  assert armed(guard)
  passing = [picture() for _ in range(10)] + [picture(person=x) for x in range(100, 1300, 200)] + [picture() for _ in range(20)]
  event, = watch(guard, passing + passing)  # the second one comes within a minute
  guard.keep(event, jpeg)
  path, = guard.waiting()
  value = guard_event(json.loads(path.read_text()))
  times = [s["ms"] for s in value["shots"]]
  assert value["camera"] == "wide-road" and times == sorted(times) and times[0] <= 500 and 9000 <= times[-1] <= 10_500 and len(times) == 21


def test_only_the_newest_wait_on_disk(tmp_path):
  guard = Guard(tmp_path)
  for i in range(KEPT + 5):
    guard.keep((1.8e9 + i, "driver", [("driver", 0., None)]), lambda small: b"x")
  assert len(guard.waiting()) == KEPT and guard.waiting()[0].name.startswith("1800000005")


def test_wrong_events_are_refused():
  good = {"version": 1, "id": "0b2ad7a0-6f2f-4a53-a6a8-6ac2f6e5a8d3", "at": 1.8e9, "camera": "driver", "shots": [{"camera": "driver", "ms": 0, "jpeg": base64.b64encode(b"<svg>").decode()}]}
  for value in (good, {**good, "shots": []}, {**good, "camera": "road"}, {**good, "id": "../../x"}):
    with pytest.raises(ValueError):
      guard_event(value)


def test_the_guard_keeps_the_cameras_requested(tmp_path, monkeypatch):
  monkeypatch.setenv("FORMOSALINK_CAMERA_LEASE", str(tmp_path / "lease.json"))
  cameras.guarding.update(cameras.CAMERAS)
  try:
    cameras.save_lease(sorted(cameras.guarding.union([])), 15)
    assert cameras.camera_requested()
  finally:
    cameras.guarding.clear()
