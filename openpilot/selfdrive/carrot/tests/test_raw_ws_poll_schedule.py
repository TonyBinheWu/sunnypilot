import asyncio
from types import SimpleNamespace

from openpilot.selfdrive.carrot.realtime.transports.raw_ws import RawWsHub


def test_empty_read_retries_before_the_next_display_interval():
  hub = RawWsHub(messaging=None)

  assert hub._next_read_delay(0.05, payload_received=False) == hub.EMPTY_READ_RETRY
  assert hub._next_read_delay(0.05, payload_received=True) == 0.05


def test_empty_read_retry_never_exceeds_a_fast_service_cadence():
  hub = RawWsHub(messaging=None)

  assert hub._next_read_delay(0.009, payload_received=False) == 0.009
  assert hub._next_read_delay(0.0, payload_received=False) == hub.MIN_POLL_SLEEP


def test_services_that_are_nearly_due_share_one_message(monkeypatch):
  """Two services at slightly different times wake the browser once, and each stays at its own rate."""
  from openpilot.selfdrive.carrot.realtime.transports import raw_ws
  reads, sent = {'carState': 0, 'modelV2': 0}, []

  class Socket:
    def __init__(self, service):
      self.service = service

    def receive(self, non_blocking):
      reads[self.service] += 1
      return self.service.encode()

    def close(self):
      pass

  class Client:
    closed = False

    async def send_bytes(self, data):
      sent.append(data)

    async def close(self, **kwargs):
      self.closed = True

  monkeypatch.setattr(raw_ws, 'encode_carrot_state_batch', lambda frames: frames)
  hub = RawWsHub(messaging=SimpleNamespace(sub_sock=lambda service, conflate: Socket(service)))
  monkeypatch.setattr(hub, '_compact_frame', lambda service, payload: payload)

  async def watch():
    client = Client()
    await hub.register_compact_many(['carState', 'modelV2'], client)
    await asyncio.sleep(1.)
    await hub.stop_all()
  asyncio.run(watch())
  assert 45 <= reads['carState'] <= 80 and 15 <= reads['modelV2'] <= 22
  assert len(sent) <= reads['carState'] + 5  # the slower one rarely needs a message of its own
  assert any(len(frames) == 2 for frames in sent)
