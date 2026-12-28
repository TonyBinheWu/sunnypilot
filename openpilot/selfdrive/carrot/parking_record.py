#!/usr/bin/env python3
"""A guided recording of the car's own parking assistant (RSPA), complete in the rlog: the steps the driver marks and small pictures of both
road cameras. Listens only, nothing is sent to the car.

The web server keeps the plan in PLAN. While it is fresh and the car is on, manager runs this process, which copies it into the log.
"""
import json
import os
from pathlib import Path
import time

PLAN = Path('/dev/shm/parking-record.json')
STATE = Path('/dev/shm/parking-record-state.json')
LONGEST = 30 * 60.          # s, then it ends by itself
REPEAT = 10.                # s, so that every segment holds the whole plan
SIZE = 640, 400
QUALITY = 65
PICTURES = {'wide': .4, 'road': .8}  # s between two pictures
STATE_AGE = 3.
STEPS = ('lamps', 'back_left', 'back_right', 'parallel', 'pause', 'takeover', 'box')
RESULTS = ('running', 'done', 'unavailable', 'aborted')


def clock():
  """Seconds of the clock that logMonoTime uses."""
  return time.clock_gettime(time.CLOCK_BOOTTIME)


def read(path):
  try:
    value = json.loads(path.read_bytes())
    return value if isinstance(value, dict) else {}
  except (OSError, ValueError):
    return {}


def write(path, value):
  temporary = path.with_name(path.name + '.tmp')
  temporary.write_text(json.dumps(value, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
  os.replace(temporary, path)


def running(plan, now):
  start = plan.get('start')
  return type(start) in (int, float) and 0 <= now - start < LONGEST and plan.get('end') is None


def wanted():
  """For manager: whether a recording was asked for."""
  return PLAN.exists() and running(read(PLAN), clock())


def newest_segment(root, route):
  """Number of the segment that is being written, None without one."""
  numbers = []
  try:
    for name in os.listdir(root):
      head, _, number = name.rpartition('--')
      if route and head == route and number.isdecimal():
        numbers.append(int(number))
  except OSError:
    return None
  return max(numbers, default=None)


def small_picture(buf):
  """JPEG of an NV12 picture, reduced before the colors are converted."""
  import cv2
  import numpy as np
  data = np.frombuffer(buf.data, dtype=np.uint8)
  y = data[:buf.height * buf.stride].reshape(buf.height, buf.stride)[:, :buf.width]
  uv = data[buf.uv_offset:buf.uv_offset + buf.height // 2 * buf.stride].reshape(buf.height // 2, buf.stride)[:, :buf.width // 2 * 2]
  w, h = SIZE
  y = cv2.resize(y, SIZE, interpolation=cv2.INTER_AREA)
  uv = cv2.resize(uv.reshape(buf.height // 2, buf.width // 2, 2), (w // 2, h // 2), interpolation=cv2.INTER_AREA)
  bgr = cv2.cvtColorTwoPlane(y, uv, cv2.COLOR_YUV2BGR_NV12)
  ok, jpeg = cv2.imencode('.jpg', bgr, [cv2.IMWRITE_JPEG_QUALITY, QUALITY])
  return jpeg.tobytes() if ok else b''


class Camera:
  def __init__(self, name):
    self.name, self.next, self.client = name, 0., None

  def take(self, now):
    """(frame, stamp, JPEG) when the next picture is due."""
    if now < self.next:
      return None
    from msgq.visionipc import VisionIpcClient, VisionStreamType
    kind = {'wide': VisionStreamType.VISION_STREAM_WIDE_ROAD, 'road': VisionStreamType.VISION_STREAM_ROAD}[self.name]
    if self.client is None:
      self.client = VisionIpcClient('camerad', kind, True)
    if not self.client.is_connected() and not self.client.connect(False):
      self.next = now + 1.
      return None
    buf = self.client.recv(20)
    if buf is None:
      return None
    self.next = now + PICTURES[self.name]
    return self.client.frame_id, self.client.timestamp_eof, small_picture(buf)


class Recorder:
  def __init__(self, send, plan=PLAN, state=STATE, spaces=None):
    self.send, self.plan_path, self.state_path, self.spaces_path = send, plan, state, spaces
    self.plan, self.sent, self.pictures, self.stated, self.spaces_stamp = None, 0., 0, 0., None

  def tick(self, now, car=None):
    """False once the recording is over. The last state of the plan is always logged."""
    plan = read(self.plan_path)
    if plan != self.plan or now - self.sent >= REPEAT:
      self.plan, self.sent = plan, now
      self.send(info=json.dumps({'plan': plan}, ensure_ascii=False))
    if self.spaces_path is not None:
      spaces = read(self.spaces_path)
      if spaces.get('stamp') != self.spaces_stamp:
        self.spaces_stamp = spaces.get('stamp')
        self.send(info=json.dumps({'spaces': spaces}))
    if now - self.stated >= .5:
      self.stated = now
      write(self.state_path, {'stamp': now, 'pictures': self.pictures, 'speed': None if car is None else round(float(car.vEgo), 2),
                              'gear': '' if car is None else str(car.gearShifter)})
    return running(plan, now)

  def picture(self, camera, frame, stamp, jpeg):
    if jpeg:
      self.pictures += 1
      self.send(camera=camera, frame=frame, stamp=stamp, jpeg=jpeg)


def main():
  import openpilot.cereal.messaging as messaging
  from openpilot.common.realtime import Ratekeeper
  from openpilot.common.swaglog import cloudlog
  from openpilot.selfdrive.ui.onroad.scene_parking import PACKET
  os.nice(10)
  pm, sm = messaging.PubMaster(['parkingRecord']), messaging.SubMaster(['carState'])

  def send(info='', camera='', frame=0, stamp=0, jpeg=b''):
    msg = messaging.new_message('parkingRecord', valid=True)
    record = msg.parkingRecord
    record.info, record.camera, record.frameId, record.timestampEof, record.jpeg = info, camera, frame, stamp, jpeg
    pm.send('parkingRecord', msg)

  recorder, cameras, keeper = Recorder(send, spaces=PACKET), [Camera(name) for name in PICTURES], Ratekeeper(10, None)
  time.sleep(.5)  # until loggerd listens
  while True:
    sm.update(0)
    if not recorder.tick(clock(), sm['carState'] if sm.alive['carState'] else None):
      break
    for camera in cameras:
      try:
        taken = camera.take(time.monotonic())
      except Exception:
        cloudlog.exception('parking record: no picture')
        camera.next = time.monotonic() + 5.
        continue
      if taken is not None:
        recorder.picture(camera.name, *taken)
    keeper.keep_time()
  # Manager ends the process. Leaving earlier would count as a crash.
  while True:
    time.sleep(1)


if __name__ == '__main__':
  main()
