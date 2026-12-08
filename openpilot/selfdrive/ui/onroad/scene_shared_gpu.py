"""One optional Nano job between completed driving frames, in the Chestnut owner."""
import array
import json
import math
import os
from pathlib import Path
import socket
import tempfile
import time

import numpy as np

from openpilot.selfdrive.ui.onroad.scene_yolox import MODEL_SHA256, ROAD_INPUT, ROAD_THRESHOLD, padded_input

CHANNEL = Path('/dev/shm/carrot-scene-owner') / 'request.sock'
SHAPE = (ROAD_INPUT[1], ROAD_INPUT[0], 3)
PERIOD = .05
RESERVE = .006


def qualification(key, width, height):
  from openpilot.common import sunny_models
  model = sunny_models.model_file(key)
  from openpilot.system.hardware.usbgpu import get_usbgpu_device
  bridge = get_usbgpu_device()
  identity = [Path('/etc/machine-id').read_text().strip(),
              [bridge.product, bridge.product_id, bridge.speed_mbps] if bridge else None, sunny_models.catalog()[key]['sha256'], sunny_models.RUNTIME_REF, MODEL_SHA256,
              os.uname().release, width, height, 'gfx1200']
  return model.with_name(model.name + '.scene-budget.json'), identity


def save_comparison(key, width, height, cost, passed):
  path, identity = qualification(key, width, height)
  with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as tmp:
    json.dump(dict(identity=identity, cost=cost, passed=passed), tmp)
  os.replace(tmp.name, path)


class SharedOwner:
  @classmethod
  def open(cls, key, width, height, device):
    path, identity = qualification(key, width, height)
    if not path.exists():
      return None
    record = json.loads(path.read_text())
    cost = record['cost']
    usb = device.is_usb() if callable(device.is_usb) else device.is_usb
    if not (identity[1] and usb and device.arch == 'gfx1200' and record['passed'] is True and record['identity'] == identity
            and 0 < cost < PERIOD-RESERVE):
      return None
    from openpilot.selfdrive.ui.onroad.scene_chestnut import TinyYolo
    net = TinyYolo('AMD', .15)
    blank = np.zeros(SHAPE, np.uint8)
    for i in range(5):
      start = time.monotonic()
      net.infer(blank)
      if i >= 3 and time.monotonic()-start > cost:
        return None
    return cls(net, cost)

  def __init__(self, net, cost):
    self.net, self.cost = net, cost
    CHANNEL.parent.mkdir(mode=0o700, exist_ok=True)
    if CHANNEL.parent.stat().st_uid != os.getuid() or CHANNEL.parent.stat().st_mode & 0o077:
      raise ValueError('expected a private local IPC directory')
    CHANNEL.unlink(missing_ok=True)  # only the process holding the GPU owner lock gets here
    self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    self.sock.bind(str(CHANNEL))
    self.sock.setblocking(False)

  def close(self):
    self.sock.close()
    try:
      CHANNEL.unlink(missing_ok=True)
    except OSError:
      pass  # The closed socket cannot accept requests.

  def service(self, deadline):
    if time.monotonic()+self.cost+RESERVE >= deadline:
      return True
    try:
      payload, ancillary, flags, address = self.sock.recvmsg(8, socket.CMSG_SPACE(4))
    except BlockingIOError:
      return True
    fds = array.array('i')
    for level, typ, data in ancillary:
      if (level, typ) == (socket.SOL_SOCKET, socket.SCM_RIGHTS):
        fds.frombytes(data[:len(data)//4*4])
    try:
      now = time.monotonic()
      if flags or len(fds) != 1 or len(payload) != 8 or not address:
        return True
      expires = int.from_bytes(payload, 'little')*1e-9
      if not now+self.cost < expires <= now+.12:
        return True
      if os.fstat(fds[0]).st_size != math.prod(SHAPE):
        return True
      raw = os.pread(fds[0], math.prod(SHAPE), 0)
      if time.monotonic()+self.cost+RESERVE >= deadline:
        return True
      boxes = self.net.infer(np.frombuffer(raw, np.uint8).reshape(SHAPE))
      if time.monotonic() < expires:
        try:
          self.sock.sendto(json.dumps(boxes).encode(), address)
        except (ConnectionRefusedError, FileNotFoundError, BlockingIOError):
          pass
      finish = time.monotonic()
      return finish-now <= self.cost and finish+RESERVE < deadline
    finally:
      for fd in fds:
        os.close(fd)


def request(frame, cpu):
  if not CHANNEL.exists():
    return None
  image, viewport = padded_input(frame.image, ROAD_INPUT)
  expires = min(frame.stamp+.65, time.monotonic()+.065)
  if expires <= time.monotonic():
    return None
  with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
    client.bind('')
    client.setblocking(False)
    with tempfile.TemporaryFile(dir='/dev/shm') as frame_file:
      fd = frame_file.fileno()
      if os.write(fd, memoryview(image).cast('B')) != image.nbytes:
        return None
      client.sendmsg([int(expires*1e9).to_bytes(8, 'little')],
                     [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [fd]))], 0, str(CHANNEL))
      client.settimeout(max(.001, expires-time.monotonic()))
      boxes = json.loads(client.recv(65536))
      if time.monotonic() < expires:
        return cpu.confirm_frame(frame, boxes, viewport, ROAD_THRESHOLD)
  return None
