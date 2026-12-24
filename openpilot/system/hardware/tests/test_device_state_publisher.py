"""deviceState has to keep coming while its loop is stuck, but not forever, and the place it is stuck at has to be logged."""
import functools
import importlib.util
import itertools
import tempfile
import threading
import time
from pathlib import Path

import capnp

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("device_state_publisher", ROOT / "system/hardware/device_state_publisher.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@functools.lru_cache  # the same schema cannot be loaded twice in one process
def event_type():
  tmp_path = Path(tempfile.mkdtemp())
  path = tmp_path / "e.capnp"
  path.write_text("@0xd1c6b1f3a9e8c7b5; struct Event { logMonoTime @0 :UInt64; temp @1 :Float32; }")
  return capnp.load(str(path)).Event


def make():
  event = event_type()

  def to_message(data):
    with event.from_bytes(data) as reader:
      return reader.as_builder()
  now, sent, logs = [0.0], [], []
  publisher = module.DeviceStatePublisher(lambda d: sent.append((now[0], to_message(d))), to_message, logs.append, lambda: now[0])
  return event, now, sent, logs, publisher


def simulate(stall):
  event, now, sent, logs, publisher = make()
  sends = [i * 0.5 for i in range(20)]
  sends += [sends[-1] + stall + i * 0.5 for i in range(20)]
  for step in range(int((sends[-1] + 0.3) * 10)):
    now[0] = step / 10
    if sends and now[0] >= sends[0]:
      sends.pop(0)
      publisher.send(event.new_message(temp=60.0))
    publisher.check()
  times = [t for t, _ in sent]
  assert all(m.temp == 60.0 for _, m in sent)
  assert all(a[1].logMonoTime <= b[1].logMonoTime for a, b in itertools.pairwise(sent))
  return max(b - a for a, b in itertools.pairwise(times)), len(sent), logs


def test_normal_operation_adds_nothing():
  gap, count, logs = simulate(0.5)
  assert count == 40 and not logs and gap < 0.7


def test_stall_is_bridged():
  for stall in (3.1, 8.0, 14.0):
    gap, _, logs = simulate(stall)
    assert gap < 1.0 and len(logs) == 2 and "over after" in logs[1]


def test_endless_stall_is_still_reported():
  gap, _, _ = simulate(40.0)
  assert gap > 5.0  # selfdrived calls the message missing after 5 s


def test_real_threads_name_the_line():
  event = event_type()
  sent, logs, end = [], [], threading.Event()

  def to_message(data):
    with event.from_bytes(data) as reader:
      return reader.as_builder()
  publisher = module.DeviceStatePublisher(lambda d: sent.append(time.monotonic()), to_message, logs.append)

  def slow_sensor():
    time.sleep(2.5)

  def loop():
    publisher.send(event.new_message())
    slow_sensor()
    publisher.send(event.new_message())
  threads = [threading.Thread(target=loop), threading.Thread(target=publisher.run, args=(end,))]
  for t in threads:
    t.start()
  threads[0].join()
  end.set()
  threads[1].join()
  assert max(b - a for a, b in itertools.pairwise(sent)) < 1.1
  assert "slow_sensor" in logs[0]
