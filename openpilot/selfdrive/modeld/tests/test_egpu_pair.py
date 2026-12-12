from types import SimpleNamespace

import pytest

from openpilot.selfdrive.modeld.paired_sunny import PairedSunny


class Endpoint:
  def __init__(self, usb, clock):
    self.usbgpu = usb
    self.clock = clock
    self.views = {}
    self.sent = []
    self.closed = False
    self.staged = 0
    self.lag = 24 if usb else 18
    self.stale = False

  def stage(self, buffers):
    self.staged += 1

  def put_nowait(self, request):
    assert not self.closed
    self.sent.append(request)
    self.ready_at = self.clock[0] + self.lag * 1_000_000

  def receive(self, timeout):
    deadline = self.clock[0] + round(timeout * 1e9)
    if self.ready_at > deadline:
      self.clock[0] = deadline
      raise TimeoutError
    self.clock[0] = max(self.clock[0], self.ready_at)
    result = (self.sent[-1][1] if not self.stale else (0, 0, 0, 0), {'plan': self.usbgpu, 'sequence': len(self.sent)})
    return (*result, self.ready_at) if self.usbgpu else result

  def close(self):
    self.closed = True


@pytest.fixture
def setup():
  now = [0]
  big, small = Endpoint(True, now), Endpoint(False, now)
  small.image_owner = big
  route = PairedSunny(small, big, clock=lambda: now[0], sender=lambda ep: SimpleNamespace(requests=ep, close=lambda: None))

  def submit(number, *, skew=0, age=0, wide_age=0, **kwargs):
    stamp = 1_000_000_000 + 50_000_000 * number
    now[0] = stamp + age
    def meta(offset, lag=0):
      return SimpleNamespace(frame_id=number, timestamp_sof=stamp-25_000_000+offset, timestamp_eof=stamp-lag)
    result = route.run(meta(0), meta(skew, wide_age), {}, {}, {}, kwargs.pop('prepare', False), **kwargs)
    return result, now[0]
  return submit, route, small, big


def test_same_pair_two_workers_single_stage_and_preserved_history(setup):
  submit, route, small, big = setup
  for i in range(40):
    result, previous = submit(i)
    assert result['plan'] is True
  big.lag = 36
  result, stamp = submit(40)
  assert result['plan'] is False and route.fault == 'TimeoutError'
  assert stamp - previous == 51_000_000  # do not underreport the 1 ms of extra wait
  assert small.staged == 41 and not big.staged and big.closed and not small.closed
  assert big.sent == small.sent and len(big.sent) == 41
  with pytest.raises(RuntimeError):
    submit(41)


def test_preparation_has_no_publishable_result(setup):
  submit, route, small, big = setup
  assert submit(1, prepare=True)[0] is None
  assert submit(2)[0]['plan'] and not route.retired
  assert len(big.sent) == len(small.sent) == 2


def test_panda_veto_keeps_current_local_result_and_does_not_dispatch_to_external(setup):
  submit, route, small, big = setup
  def veto():
    raise RuntimeError('low voltage')
  assert submit(1, veto=veto)[0]['plan'] is False
  assert route.retired and big.closed and not big.sent and len(small.sent) == 1 and not small.closed


@pytest.mark.parametrize('bad', ['mismatched', 'late', 'duplicate', 'skew', 'stale'])
def test_invalid_standby_or_camera_pair_retires_both(setup, bad):
  submit, route, small, big = setup
  submit(1)
  small.stale = bad == 'mismatched'
  if bad == 'late':
    small.lag = 36
  with pytest.raises((TimeoutError, ValueError)):
    submit(1 if bad == 'duplicate' else 2, skew=20_000_001 if bad == 'skew' else 0, age=50_000_000 if bad == 'stale' else 0)
  assert small.closed and big.closed and route.retired


def test_mismatched_external_is_never_published(setup):
  submit, route, small, big = setup
  big.stale = True
  assert submit(1)[0]['plan'] is False and route.fault == 'ValueError'
  assert big.closed and not small.closed


def test_older_wide_image_bounds_both_workers(setup):
  submit, route, small, big = setup
  with pytest.raises(TimeoutError):
    submit(1, age=20_000_000, wide_age=14_000_000)
  assert small.closed and big.closed and route.retired


def test_fast_gpu_stall_does_not_consume_a_new_25ms_slot(setup):
  submit, route, small, big = setup
  small.lag, big.lag = 12, 7
  for n in range(12):
    output, previous = submit(n)
    assert output['plan']
  big.lag = 60
  result, stamp = submit(12)
  assert not result['plan'] and route.pending and route.winner is small
  assert stamp - previous == 50_000_000
  assert not submit(13)[0]['plan'] and route.fault == 'TimeoutError'
  assert big.closed and not small.closed


@pytest.mark.parametrize('delay,stale,restored', [(13, False, True), (13, True, False), (36, False, False)])
def test_only_timely_previous_completion_permits_next_frame_without_republishing(setup, delay, stale, restored):
  submit, route, small, big = setup
  small.lag, big.lag = 12, 7
  for n in range(10):
    assert submit(n)[0]['plan']
  big.lag = delay
  assert not submit(10)[0]['plan'] and route.pending
  big.stale = stale
  big.lag = 6
  output, _ = submit(11)
  assert output == {'plan': restored, 'sequence': 12}
  assert route.winner is (big if restored else small)
  assert route.retired is not restored and route.pending is None
  assert len(big.sent) == (12 if restored else 11)


def test_veto_does_not_cancel_local_request_before_completion(setup):
  submit, route, small, _ = setup
  closed = []
  original = small.receive
  def receive(timeout):
    assert not closed
    return original(timeout)
  def veto():
    raise ValueError
  small.receive = receive
  route.ltx.close = lambda: closed.append(True)
  assert not submit(1, veto=veto)[0]['plan']
  assert closed and route.winner is small


def test_early_local_with_unqualified_gpu_still_waits_for_peer(setup):
  submit, route, small, big = setup
  small.lag, big.lag = 12, 7
  for n in range(7):
    assert submit(n)[0]['plan']
  big.lag = 23
  assert submit(7)[0]['plan'] and route.ready_streak == 0


def test_camera_processing_leaves_room_for_fallback(setup):
  submit, route, small, big = setup
  small.lag, big.lag = 16, 31
  output, stamp = submit(0, age=23_000_000)
  assert not output['plan'] and stamp == 1_048_000_000
  assert big.closed and not small.closed


def test_early_camera_pair_does_not_extend_wait_during_gpu_stall(setup):
  submit, route, small, big = setup
  small.lag, big.lag = 12, 7
  for n in range(9):
    result, previous = submit(n, age=23_000_000)
    assert result['plan']
  big.lag = 60
  result, stamp = submit(9, age=15_000_000)
  assert stamp - previous == 42_000_000
  assert not result['plan'] and route.pending and route.winner is small


@pytest.mark.parametrize('gpu_ms,stale,healthy', [(7, False, True), (7, True, False), (13, False, False), (60, False, False)])
def test_late_local_consumes_reserve_without_reusing_expired_gpu_plan(setup, gpu_ms, stale, healthy):
  submit, route, small, big = setup
  small.lag, big.lag, big.stale = 13, gpu_ms, stale
  result, stamp = submit(0, age=36_000_000)
  assert stamp == 1_049_000_000 and not result['plan'] and route.winner is small
  assert not route.pending and route.retired is not healthy
  if healthy:
    assert submit(1)[0] == {'plan': True, 'sequence': 2}
  else:
    assert big.closed and not small.closed


def test_mismatched_navigation_contract_rejected(setup):
  _, _, small, big = setup
  big.views = {'nav_map': None}
  with pytest.raises(ValueError):
    PairedSunny(small, big)
