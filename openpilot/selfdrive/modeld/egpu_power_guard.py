"""In-worker Chestnut interlock. Bridge samples are not measurements at the vehicle socket."""
import ctypes
import json
import os
import stat
import struct
import time
import threading
from enum import Enum
from functools import cache
from pathlib import Path
from typing import NamedTuple

from openpilot.common import device_inference as policy
from openpilot.common.device_inference import STANDARD_ONLY

MAX_PPT_W = 90  # independent-meter bench, separate from confirmed C4 direct supply
TRIP = Path('/dev/shm/carrot-chestnut-power-trip')
MAX_GAP = .050
DERATED_W = 85
MIN_MV = 11900
TOYOTA_MIN_MV = 11400  # chosen by the owner: these cars often supply less. The current limit stays the one of 12 V.
RAV4_HYBRID_MIN_MV = 11000  # chosen by the owner for the eGPU at the lighter socket, the lowest any car gets (PCIe allows 12 V - 8 %)
BRIDGE_BUDGET_UW = 105_000_000  # provisional 150 W x 70%, never inferred from vehicle fingerprint
DERATE_UW = 100_000_000
SAMPLE_TIMEOUT_MS = 5
METER_MAX_AGE_NS = 50_000_000


@cache
def min_mv() -> int:
  """The cutoff of this car, read once per process. Every doubt keeps the normal one."""
  try:
    from openpilot.cereal import car
    from openpilot.common.params import Params
    params = Params()
    raw = params.get('CarParams') or params.get('CarParamsPersistent')  # the worker may start before the car is known
    if raw:
      with car.CarParams.from_bytes(raw) as CP:
        if CP.brand == 'toyota':  # Lexus as well
          hybrid = CP.flags & 1  # ToyotaFlags.HYBRID
          return RAV4_HYBRID_MIN_MV if CP.carFingerprint == 'TOYOTA_RAV4_TSS2' and hybrid else TOYOTA_MIN_MV
  except Exception:
    pass
  return MIN_MV


def panda_min_mv() -> int:
  """The Panda of the RAV4 hybrid reads 0.5 V under the supply, from its own 0.6 ohm cable at 0.85 A."""
  limit = min_mv()
  return limit - 500 if limit == RAV4_HYBRID_MIN_MV else limit


def power_limit():
  if STANDARD_ONLY:
    return 0
  if policy.C4:
    return 0 if TRIP.exists() else policy.DIRECT_PPT.get(policy.direct_rating(), 0)
  return MAX_PPT_W


_FAULT_TAGS = {
  'low Panda supply voltage': 'Panda voltage',
  'supply fault': 'supply fault',
  'voltage outside qualified window': 'bridge voltage',
  'voltage above qualified window': 'high voltage',
  'current unavailable or bridge budget exhausted': 'bridge budget',
  'late voltage sample': 'late sample',
  'late snapshot check': 'late snapshot',
  'stale bridge watchdog': 'stale bridge',
  'supply watchdog missed deadline': 'sample gap',
  'direct 12V headroom exhausted': 'input reserve',
  'socket reserve exhausted': 'input reserve',
  'SMU power or thermal trip': 'SMU limit',
  'PPT readback mismatch': 'PPT mismatch',
  'late power check': 'late check',
}


def latch_trip(fault=None):
  # Match chestnut_watch.c. First writer wins, including a legacy empty latch.
  try:
    fd = os.open(TRIP, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    try:
      reason = _FAULT_TAGS.get(getattr(fault, 'reason', ''), 'guard fault')
      os.write(fd, f'{os.getpid()}:{reason}'.encode('ascii'))
    finally:
      os.close(fd)
  except OSError:
    pass  # A full tmpfs must not prevent worker termination.


def trip(fault=None):
  latch_trip(fault)
  os._exit(78)


class PowerFault(RuntimeError):
  def __init__(self, reason):
    self.reason = reason.partition(' (')[0]
    super().__init__(f'Chestnut interlock: {reason}')


class MeterReading(NamedTuple):
  sample_ns: int
  voltage_mv: int
  current_ma: int

  @property
  def microwatts(self):
    return self.voltage_mv * self.current_ma

  def validate(self, now_ns, rated_w, previous=None):
    if (type(rated_w) is not int or rated_w not in (150, 180) or
        not all(type(v) is int for v in self) or self.sample_ns <= 0 or
        not 0 <= now_ns - self.sample_ns < METER_MAX_AGE_NS or
        not min_mv() <= self.voltage_mv <= 16000 or self.current_ma <= 0):
      raise PowerFault('stale or invalid socket measurement')
    if previous is not None and self != previous and self.sample_ns <= previous.sample_ns:
      raise PowerFault('inconsistent socket sample sequence')
    if self.microwatts >= rated_w * 700_000:
      raise PowerFault('socket reserve exhausted')


def _unique_fields(pairs):
  record = dict(pairs)
  if len(record) != len(pairs):
    raise PowerFault('ambiguous socket measurement')
  return record


def socket_rating():
  rating = os.environ.get('CARROT_SOCKET_WATTS')
  if rating not in ('150', '180'):
    raise PowerFault('missing or unqualified accessory rating')
  return int(rating)


def socket_sample(rated_w, *, path='/dev/shm/carrot-socket-meter.json', clock=time.monotonic_ns):
  # Independent, upstream 12 V meter. Never derive these numbers from SMU PPT
  # or the downstream bridge. Require atomic snapshots from the same boot.
  try:
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    try:
      meta = os.fstat(fd)
      if (not stat.S_ISREG(meta.st_mode) or meta.st_size > 512 or
          (os.name == 'posix' and (meta.st_uid not in (0, os.geteuid()) or meta.st_mode & 0o022))):
        raise PowerFault('invalid meter source')
      raw = os.read(fd, 513)
    finally:
      os.close(fd)
    if len(raw) > 512:
      raise PowerFault('oversized meter snapshot')
    record = json.loads(raw, object_pairs_hook=_unique_fields)
    if record['fault'] is not False:
      raise PowerFault('socket meter fault')
    sample = MeterReading(record['sample_ns'], record['voltage_mv'], record['current_ma'])
    sample.validate(clock(), rated_w)
    return sample
  except (OSError, KeyError, TypeError, ValueError, RecursionError) as exc:
    raise PowerFault('socket meter unavailable') from exc


def smu_metrics(smu):
  # The driver reserves a 16 KiB SMU buffer. Use the layout of the loaded
  # firmware module, never an assumed byte offset or the motherboard's GPU.
  mod = smu.smu_mod
  layout = mod.SmuMetricsExternal_t
  size = ctypes.sizeof(layout)
  if not 0 < size <= 0x4000:
    raise PowerFault('unsupported SMU metrics layout')
  smu._send_msg(mod.PPSMC_MSG_TransferTableSmu2Dram, mod.TABLE_SMU_METRICS, timeout=10)
  data = bytearray(smu.adev.vram.view(smu.driver_table_paddr, size)[:])
  if len(data) != size:
    raise PowerFault('incomplete SMU metrics')
  metrics = layout.from_buffer(data).SmuMetrics
  return metrics.AvgTemperature[mod.TEMP_HOTSPOT], metrics.AvgTemperature[mod.TEMP_MEM], metrics.AverageSocketPower


def configure_guarded_load():
  """Only for the dedicated diagnostic/replay process, before importing tinygrad."""
  preflight()
  cap = power_limit()
  if not cap or 'AM_PERF_LEVEL' in os.environ or os.environ.get('AM_POWER_LIMIT', str(cap)) != str(cap):
    raise PowerFault('missing or conflicting guarded power profile')
  os.environ['AM_POWER_LIMIT'] = str(cap)
  return cap


def diagnostic_load():
  """The manual hardware check must use the same exclusive owner and power policy as modeld."""
  from openpilot.selfdrive.modeld.precompiled_worker import claim_gpu_owner
  claim_gpu_owner()
  cap = configure_guarded_load()
  from tinygrad import Device, Tensor
  guard = attach(Device['AMD'], cap)
  x = Tensor.rand(1 << 20).realize()
  for _ in range(8):
    guard.check()
    x.numpy()
  guard.check()


def check_auxiliary_voltage(sm, model, now_ns):
  """Panda at 2 Hz is a supplemental veto. It cannot clear a bridge fault."""
  if auxiliary_low(sm, now_ns):
    if policy.C4:
      latch_trip(PowerFault('low Panda supply voltage'))
    model.failed = True
    model.close()
    raise PowerFault('low Panda supply voltage')


def lat2v_power_ok(sm, now_ns):
  if TRIP.exists():
    return False
  if auxiliary_low(sm, now_ns):
    latch_trip(PowerFault('low Panda supply voltage'))
    return False
  return True


def auxiliary_low(sm, now_ns):
  key = 'peripheralState'
  if not sm.valid[key] or not 0 < sm.logMonoTime[key] <= now_ns or now_ns - sm.logMonoTime[key] > 1_000_000_000:
    return False
  state = sm[key]
  return str(state.pandaType) != 'unknown' and state.voltage < panda_min_mv()


BOARD_CEILING_UW = 150_000_000


def board_budget_uw(direct):
  if direct is Supply.STOCK:
    return BRIDGE_BUDGET_UW
  # A confirmed socket label sets the input budget, independently of GPU PPT.
  if type(direct) is not int or direct not in policy.DIRECT_PPT:
    raise PowerFault('invalid direct socket rating')
  return min(BOARD_CEILING_UW, direct * 700_000, 120_000_000 if direct == 180 else BOARD_CEILING_UW)


def bridge_power_uw(mv, ma, fault, *, direct=None):
  if type(fault) is not bool or fault:
    raise PowerFault('supply fault')
  if type(mv) is int and mv > 16000:
    raise PowerFault('voltage above qualified window')
  if type(mv) is not int or mv < min_mv():
    raise PowerFault('voltage outside qualified window')
  budget = BRIDGE_BUDGET_UW if direct is None else board_budget_uw(direct)
  # Never spend the current reserve by drawing more amps at lower voltages.
  if type(ma) is not int or ma <= 0 or max(mv, 12000 if direct else 0) * ma >= budget:
    raise PowerFault('current unavailable or bridge budget exhausted')
  return mv * ma


class Supply(Enum):
  # A GPU setting, never a claim about an upstream socket.
  STOCK = 100


def _direct_supply(allow_stock):
  direct = policy.direct_rating()
  if allow_stock and direct is None:
    # Only an absent setting can use the stock profile. Explicit zero,
    # malformed records, symlinks and permission failures stay blocked.
    try:
      policy.PROFILE.lstat()
    except FileNotFoundError:
      return Supply.STOCK
    except OSError as exc:
      raise PowerFault('unreadable accessory profile') from exc
  return direct


def _ppt(direct):
  return Supply.STOCK.value if direct is Supply.STOCK else policy.DIRECT_PPT.get(direct, 0)


def configure_springbok_load():
  return _configure_stock_load('Springbok')


def configure_etcw_load(*, lat2v3=False):
  """Only ETCW workers use this path. Generic diagnostics still require a confirmed supply."""
  # lat2v-3 runs the FP32 reference graph before the live warp. Leave
  # input headroom from the first submit, before the first SMU refresh.
  return _configure_stock_load('ETCW', ceiling=74 if lat2v3 else Supply.STOCK.value)


def _configure_stock_load(model, *, ceiling=Supply.STOCK.value):
  if not policy.C4:
    raise PowerFault(f'{model} requires C4 Chestnut')
  direct = preflight(allow_stock=True)
  cap = min(ceiling, Supply.STOCK.value, _ppt(direct))
  if not cap or 'AM_PERF_LEVEL' in os.environ or os.environ.get('AM_POWER_LIMIT', str(cap)) != str(cap):
    raise PowerFault(f'conflicting {model} power profile')
  os.environ.setdefault('AM_POWER_LIMIT', str(cap))
  return cap, direct


def preflight(*, allow_stock=False):
  if STANDARD_ONLY:
    raise PowerFault('external compute disabled in standard device candidate')
  if policy.C4:
    from openpilot.common import chestnut_usb as usb
    direct = _direct_supply(allow_stock)
    if not _ppt(direct) or TRIP.exists():
      raise PowerFault('confirm the direct 12V socket rating or inspect the latched fault')
    try:
      before = usb.get_usbgpu_device()
      if before is None or before.speed_mbps < 5000 or not usb.is_current_usbgpu_firmware(before.product):
        raise PowerFault('single verified SuperSpeed bridge required')
      sample = usb.get_usbgpu_power_status(timeout_ms=20)
      after = usb.get_usbgpu_device()
      if sample is None or after != before:
        raise PowerFault('unstable bridge at startup')
      if bridge_power_uw(sample.voltage_mv, sample.current_ma, sample.fault, direct=direct) >= board_budget_uw(direct) - 5_000_000:
        raise PowerFault('no startup headroom')
    except PowerFault:
      raise
    except Exception as exc:
      raise PowerFault('direct 12V preflight unavailable') from exc
    return direct
  # Before initialising the AMD device. No additional USB owner during inference.
  from openpilot.system.hardware.usbgpu import get_usbgpu_device, get_usbgpu_power_status, is_current_usbgpu_firmware
  try:
    rated = socket_rating()
    initial = socket_sample(rated)
    if initial.microwatts >= rated * 700_000 - 5_000_000:
      raise PowerFault('no socket startup headroom')
    bridge = get_usbgpu_device()
    if bridge is None or bridge.speed_mbps < 5000 or not is_current_usbgpu_firmware(bridge.product):
      raise PowerFault('single verified SuperSpeed bridge required')
    sample = get_usbgpu_power_status(timeout_ms=20)
    if sample is None or bridge_power_uw(sample.voltage_mv, sample.current_ma, sample.fault) >= DERATE_UW:
      raise PowerFault('no startup headroom')
    # Enumeration and USB status reads may outlive the initial snapshot.
    latest = socket_sample(rated)
    latest.validate(time.monotonic_ns(), rated, initial)
    if latest.microwatts >= rated * 700_000 - 5_000_000:
      raise PowerFault('no socket startup headroom')
  except PowerFault:
    raise
  except Exception as exc:
    raise PowerFault('preflight unavailable') from exc


class BridgeWatchdog:
  """Only the owner's vendor status request runs here, never SMU commands or a second USB connection."""
  def __init__(self, sample, direct, clock=time.monotonic):
    self.sample, self.direct, self.clock = sample, direct, clock
    self.snapshot = None
    self.poll()

  def poll(self):
    started = self.clock()
    data = self.sample()
    power = bridge_power_uw(*data, direct=self.direct)
    finished = self.clock()
    if not 0 <= finished - started <= SAMPLE_TIMEOUT_MS / 1000:
      raise PowerFault('late voltage sample')
    if TRIP.exists() or (self.snapshot and not 0 <= finished - self.snapshot[0] < MAX_GAP):
      raise PowerFault('supply watchdog missed deadline')
    # A slow graph cannot derate through the SMU until its next safe boundary.
    # On loss of reserve stop the worker, including during lat2v weight upload.
    if power >= board_budget_uw(self.direct) - 5_000_000:
      raise PowerFault('direct 12V headroom exhausted')
    self.snapshot = (started, data)

  def latest(self):
    stamp, data = self.snapshot
    if TRIP.exists() or not 0 <= self.clock() - stamp < MAX_GAP:
      raise PowerFault('stale bridge watchdog')
    return data

  def run(self):
    try:
      while True:
        time.sleep(.020)
        self.poll()
    except Exception as exc:
      trip(exc)


def owner_usb_fd(link):
  # verified_handle already checked the libusb bus and address. Require a
  # unique open fd for that exact character device within this owner.
  node = Path(f'/dev/bus/usb/{link.busnum:03d}/{link.devnum:03d}')
  matches = []
  for entry in Path('/proc/self/fd').iterdir():
    try:
      if os.readlink(entry) == str(node):
        matches.append(int(entry.name))
    except FileNotFoundError:
      continue
  if len(matches) != 1 or matches[0] <= 0 or not stat.S_ISCHR(os.fstat(matches[0]).st_mode):
    raise PowerFault('ambiguous bridge descriptor')
  return matches[0]


class NativeBridgeWatchdog:
  """Same thresholds, handle and cross-process bus lock, independent of Python's GIL."""
  def __init__(self, usb, link, direct):
    from openpilot.common.usbgpu_bus_lock import USBGPU_BUS_LOCK_PATH
    self.usb = usb
    # CDLL and Path.exists both release the GIL. Reacquiring it after a
    # Python timeslice can exhaust the 5 ms deadline even for a cached read.
    # Only the snapshot reader holds the GIL. USB polling stays on its native thread.
    self.lib = ctypes.CDLL(str(Path(__file__).with_name('libchestnut_watch.so')))
    self.lib.chestnut_start.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p] + [ctypes.c_int]*4
    reader = ctypes.PYFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int))
    # CDLL releases the GIL while waiting for the native USB monitor.
    self.before_upload = getattr(self.lib, 'chestnut_before_upload', None)
    self._peaks = getattr(self.lib, 'chestnut_peaks', None)
    if self._peaks is not None:
      self._peaks.argtypes = [ctypes.POINTER(ctypes.c_int)] * 3
      self._peaks.restype = None
    self._post_peaks = getattr(self.lib, 'chestnut_post_peaks', None)
    if self._post_peaks is not None:
      self._post_peaks.argtypes = [ctypes.POINTER(ctypes.c_int)] * 3
      self._post_peaks.restype = None
    self._checked = hasattr(self.lib, 'chestnut_checked_latest')
    self._snapshot = reader(('chestnut_checked_latest' if self._checked else 'chestnut_latest', self.lib))
    self._mv, self._ma = ctypes.c_int(), ctypes.c_int()
    self._args = ctypes.byref(self._mv), ctypes.byref(self._ma)
    if self.lib.chestnut_start(owner_usb_fd(link), self.lib.chestnut_status, os.fsencode(USBGPU_BUS_LOCK_PATH), os.fsencode(TRIP),
                               min_mv(), board_budget_uw(direct) - 5_000_000, SAMPLE_TIMEOUT_MS, round(MAX_GAP*1000)):
      raise PowerFault('native watchdog unavailable')
    deadline = time.monotonic() + MAX_GAP
    while self._read() is None:
      if time.monotonic() >= deadline:
        raise PowerFault('watchdog startup timeout')
      time.sleep(.0005)

  def timing_peaks(self):
    if self._peaks is None:
      return {}
    wake, lock, ep0 = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
    self._peaks(ctypes.byref(wake), ctypes.byref(lock), ctypes.byref(ep0))
    peaks = dict(wake_us=wake.value, lock_us=lock.value, ep0_us=ep0.value)
    if self._post_peaks is not None:
      unlock, latch, commit = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
      self._post_peaks(ctypes.byref(unlock), ctypes.byref(latch), ctypes.byref(commit))
      peaks.update(unlock_us=unlock.value, latch_us=latch.value, commit_us=commit.value)
    return peaks

  def snapshot_times(self):
    if (timing := getattr(self.lib, 'chestnut_snapshot_times', None)) is None:
      return None
    times = [ctypes.c_int64() for _ in range(3)]
    timing.argtypes = [ctypes.POINTER(ctypes.c_int64)] * 3
    timing.restype = None
    timing(*(ctypes.byref(t) for t in times))
    return tuple(t.value for t in times)

  def _read(self):
    status = self._snapshot(*self._args)
    return (self._mv.value, self._ma.value, False) if status == 1 else None

  def latest(self):
    sample = self._read()
    # Older libraries lack the native latch lookup. Retain the original check.
    if sample is None or (not self._checked and TRIP.exists()):
      raise PowerFault('stale bridge watchdog')
    return sample


class PowerGuard:
  """A trip is terminal for this worker. Only a new verified startup can re-arm it."""
  before_upload = None

  def __init__(self, cap, sample, read_cap, lower_cap, clock=time.monotonic, *,
               metrics=None, rating=None, meter=socket_sample, direct=None, snapshot=False, snapshot_times=None):
    self.direct = direct
    limit = MAX_PPT_W if direct is None else _ppt(direct)
    if type(cap) is not int or not 0 < cap <= limit:
      raise PowerFault('invalid PPT request')
    self.cap = cap
    self.sample, self.read_cap, self.lower_cap, self.clock = sample, read_cap, lower_cap, clock
    # Only distinguish the source for diagnostics. Both paths keep the same deadline.
    self.timeout_reason = 'late snapshot check' if snapshot else 'late voltage sample'
    self.metrics, self.rating, self.meter = metrics, rating, meter
    self.last_meter = None
    self.measured = {}
    self.tripped = False
    self.snapshot_times = snapshot_times
    self.check_at = None
    self.last = None
    self.check()

  def check(self):
    try:
      self._check()
    except PowerFault as exc:
      if self.direct is not None:
        latch_trip(exc)
        if exc.reason == 'late snapshot check':
          # After latching only. Never retry, acquire a second USB handle or
          # let an unavailable diagnostic replace the original fault.
          try:
            detail = ''
            if self.snapshot_times is not None and (ticks := self.snapshot_times()) is not None:
              entry, events, done = ticks
              start, end = (round(t * 1e9) for t in self._late_window)
              detail = (f' before_us={(entry - start) // 1000} events_us={(events - entry) // 1000}'
                        f' read_us={(done - events) // 1000} after_us={(end - done) // 1000}')
            os.write(2, f'Chestnut snapshot: {exc}{detail}\n'.encode('ascii'))
          except Exception:
            pass
      raise

  def _check(self):
    if self.tripped:
      raise PowerFault('latched')
    self.tripped = True
    self.last = None
    try:
      start = self.clock()
      mv, ma, fault = self.sample()
      power = bridge_power_uw(mv, ma, fault, direct=self.direct)
      sampled = self.clock()
      sample_elapsed = sampled - start
      if not 0 <= sample_elapsed <= SAMPLE_TIMEOUT_MS / 1000:
        if self.snapshot_times is not None:
          self._late_window = start, sampled
        raise PowerFault(f'{self.timeout_reason} ({sample_elapsed*1000:.3f} ms)')
      derate = power >= (DERATE_UW if self.direct is None else board_budget_uw(self.direct) - 10_000_000)
      socket = {}
      reading = None
      if self.rating is not None:
        reading = self.meter(self.rating)
        if type(reading) is not MeterReading:
          raise PowerFault('missing socket timestamp')
        reading.validate(round(self.clock()*1e9), self.rating, self.last_meter)
        measured = reading.microwatts
        derate |= measured >= self.rating * 700_000 - 5_000_000
        socket = {'socket_uw': measured, 'socket_rating_w': self.rating}
      smu_ns = derate_ns = ppt_ns = 0
      if self.metrics is not None and (self.check_at is None or start >= self.check_at):
        stage = time.monotonic_ns()
        hotspot, memory, average = self.metrics()
        smu_ns = time.monotonic_ns() - stage
        # Provisional bench thresholds, not manufacturer thermal limits.
        if (not all(type(v) is int for v in (hotspot, memory, average)) or
            not 0 < hotspot < 90 or not 0 < memory < 90 or not 0 <= average <= self.cap):
          raise PowerFault('SMU power or thermal trip')
        derate |= max(hotspot, memory) >= 85
        self.measured = {'hotspot_c': hotspot, 'memory_c': memory, 'smu_avg_w': average}
      if derate and self.cap > DERATED_W:
        stage = time.monotonic_ns()
        self.lower_cap(DERATED_W)
        derate_ns = time.monotonic_ns() - stage
        self.cap, self.check_at = DERATED_W, None
      if self.check_at is None or start >= self.check_at:
        stage = time.monotonic_ns()
        value = self.read_cap()
        ppt_ns = time.monotonic_ns() - stage
        if type(value) is not int or value != self.cap:
          raise PowerFault('PPT readback mismatch')
        self.check_at = start + 1.
      finished = self.clock()
      if not 0 <= finished - start <= .035:
        # Format only on failure. The elapsed check still includes the entire
        # interval, including scheduling, metering and all stage boundaries.
        raise PowerFault(f'late power check (total_us={round((finished-start)*1e6)} sample_us={round(sample_elapsed*1e6)} '
                         f'smu_us={smu_ns//1000} derate_us={derate_ns//1000} ppt_us={ppt_ns//1000})')
      if reading is not None:
        reading.validate(round(finished*1e9), self.rating, self.last_meter)
        self.last_meter = reading
      self.last = {'bridge_mv': mv, 'bridge_w': round(power / 1e6, 2), 'ppt_w': self.cap, **self.measured, **socket}
      if self.direct is Supply.STOCK:
        self.last['stock'] = True
      elif self.direct is not None:
        self.last['direct_rating_w'] = self.direct
      self.tripped = False
    except PowerFault:
      raise
    except Exception as exc:
      raise PowerFault('monitor unavailable') from exc


def limit_etcw_boost(device, guard, key):
  """Bound short graphics bursts while the SMU's average PPT controller catches up."""
  from openpilot.common import sunny_models as library
  if key == library.LAT2V_3:
    limit, ppt = 1000, 74
  elif key in (library.ETCW, library.ETCW_CHOICE) and guard.direct is Supply.STOCK:
    limit, ppt = 1300, Supply.STOCK.value
  else:
    return
  guard.check()
  if device.arch != 'gfx1200' or guard.cap > ppt:
    raise PowerFault('unexpected ETCW power profile')
  smu = device.iface.dev_impl.smu
  clk = smu.smu_mod.PPCLK_GFXCLK
  # Same GFXCLK soft maximum as the pinned AM_SMU.set_clocks, lowering
  # only the auto ceiling. Leave all minimums and other domains alone.
  rates = smu.read_clocks((clk,)).get(clk, [])
  if not rates or not all(type(v) is int and 0 < v < 0xffff for v in rates) or min(rates) > limit:
    raise PowerFault('unsupported GFXCLK range')
  ceiling = min(limit, max(rates))
  smu._send_msg(smu.smu_mod.PPSMC_MSG_SetSoftMaxByFreq, (clk << 16) | ceiling, timeout=20)
  guard.check()
  from openpilot.selfdrive.modeld.egpu_events import log_event
  log_event('etcw_boost', model=key, gfxclk_max_mhz=ceiling, ppt_w=guard.cap)


def attach(device, cap, *, expected_direct=None):
  """Reuse the owner's custom bridge handle. Never open a second PCIe or pyusb session."""
  from openpilot.common.usbgpu_bus_lock import usbgpu_bus_lock
  try:
    from tinygrad.runtime.autogen import libusb
    if device.arch != 'gfx1200':
      raise PowerFault('unverified GPU architecture')
    iface = device.iface
    usb = iface.pci_dev.usb.usb
    from openpilot.common.chestnut_usb import verified_handle
    if not verified_handle(usb, libusb):
      raise PowerFault('no custom bridge')
    smu = iface.dev_impl.smu
    buf = (ctypes.c_ubyte * 8)()

    def sample():
      with usbgpu_bus_lock(blocking=False):
        size = libusb.libusb_control_transfer(usb.handle, 0xC0, 0xC0, 0, 0, buf, 8, SAMPLE_TIMEOUT_MS)
      if not 5 <= size <= 8:
        raise PowerFault('missing bridge response')
      mv, ma, fault = struct.unpack_from('<HhB', buf)
      return mv, ma, bool(fault)

    def read_cap():
      return smu._send_msg(smu.smu_mod.PPSMC_MSG_GetPptLimit, 0, read_back_arg=True, timeout=10)

    def lower_cap(watts):
      smu._send_msg(smu.smu_mod.PPSMC_MSG_SetPptLimit, watts, timeout=10)

    if policy.C4:
      direct = _direct_supply(expected_direct is not None)
      if (TRIP.exists() or (expected_direct is not None and direct != expected_direct)
          or not 0 < cap <= _ppt(direct)):
        raise PowerFault('unconfirmed direct power profile')
      from openpilot.common.chestnut_usb import get_usbgpu_device
      link = get_usbgpu_device()
      if not link or link.speed_mbps < 5000:
        raise PowerFault('lost USB bridge')
      monitor = NativeBridgeWatchdog(usb, link, direct) if expected_direct is not None else BridgeWatchdog(sample, direct)
      guard = PowerGuard(cap, monitor.latest, read_cap, lower_cap, metrics=lambda: smu_metrics(smu),
                         direct=direct, snapshot=True, snapshot_times=getattr(monitor, 'snapshot_times', None))
      if expected_direct is not None:
        guard.before_upload = monitor.before_upload
        guard.timing_peaks = getattr(monitor, "timing_peaks", None)
      guard.link_mbps = link.speed_mbps
      if expected_direct is None:
        threading.Thread(target=monitor.run, name='chestnut-power', daemon=True).start()
      return guard
    return PowerGuard(cap, sample, read_cap, lower_cap, metrics=lambda: smu_metrics(smu), rating=socket_rating(), meter=socket_sample)
  except PowerFault:
    raise
  except Exception as exc:
    raise PowerFault('unsupported driver or bridge') from exc
