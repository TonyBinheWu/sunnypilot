"""In-worker Chestnut interlock. Bridge samples are not measurements at the vehicle socket."""
import ctypes
import json
import os
import stat
import struct
import atexit
from contextlib import contextmanager
import time
from pathlib import Path
from typing import NamedTuple

from openpilot.common import device_inference as policy
from openpilot.common.device_inference import STANDARD_ONLY

MAX_PPT_W = 90  # independent-meter bench, separate from confirmed C4 direct supply
TRIP = Path('/dev/shm/carrot-chestnut-power-trip')
MAX_GAP = .050
DERATED_W = 85
MIN_MV = 11900
BRIDGE_BUDGET_UW = 105_000_000  # provisional 150 W x 70%, never inferred from vehicle fingerprint
DERATE_UW = 100_000_000
SAMPLE_TIMEOUT_MS = 5
METER_MAX_AGE_NS = 50_000_000


def power_limit():
  if STANDARD_ONLY:
    return 0
  if policy.C4:
    return 0 if TRIP.exists() else policy.DIRECT_PPT.get(policy.direct_rating(), 0)
  return MAX_PPT_W


def latch_trip():
  try:
    TRIP.touch(mode=0o600, exist_ok=True)
  except OSError:
    pass  # A full tmpfs must not prevent worker termination.


def trip(reason):
  # Record only bounded hardware diagnostics to tmpfs, never wait for stderr
  # or a consumer of the model IPC channel before exiting.
  try:
    fd = os.open(TRIP, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
      os.write(fd, str(reason).encode('ascii', errors='replace')[:240])
    finally:
      os.close(fd)
  except OSError:
    latch_trip()
  finally:
    os._exit(78)


class PowerFault(RuntimeError):
  def __init__(self, reason):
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
        not MIN_MV <= self.voltage_mv <= 16000 or self.current_ma <= 0):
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


def diagnostic_load():
  """The manual hardware check must use the same exclusive owner and power policy as modeld."""
  from openpilot.selfdrive.modeld.precompiled_worker import claim_gpu_owner
  from openpilot.selfdrive.modeld.egpu_power import configure_chestnut_power
  claim_gpu_owner()
  cap = configure_chestnut_power()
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
      latch_trip()
    model.failed = True
    model.close()
    raise PowerFault('low Panda supply voltage')


def lat2v_power_ok(sm, now_ns):
  if TRIP.exists():
    return False
  if auxiliary_low(sm, now_ns):
    latch_trip()
    return False
  return True


def auxiliary_low(sm, now_ns):
  key = 'peripheralState'
  if not sm.valid[key] or not 0 < sm.logMonoTime[key] <= now_ns or now_ns - sm.logMonoTime[key] > 1_000_000_000:
    return False
  state = sm[key]
  return str(state.pandaType) != 'unknown' and state.voltage < MIN_MV


def bridge_power_uw(mv, ma, fault, *, direct=None):
  if type(fault) is not bool or fault:
    raise PowerFault('supply fault')
  if type(mv) is not int or not MIN_MV <= mv <= 16000:
    raise PowerFault('voltage outside qualified window')
  budget = BRIDGE_BUDGET_UW if direct is None else direct * 700_000
  # Never spend the current reserve by drawing more amps at lower voltages.
  if type(ma) is not int or ma <= 0 or max(mv, 12000 if direct else 0) * ma >= budget:
    raise PowerFault('current unavailable or bridge budget exhausted')
  return mv * ma


def preflight():
  if STANDARD_ONLY:
    raise PowerFault('external compute disabled in standard device candidate')
  if policy.C4:
    from openpilot.common import chestnut_usb as usb
    direct = policy.direct_rating()
    if direct is None or not power_limit():
      raise PowerFault('confirm the direct 12V socket rating or inspect the latched fault')
    try:
      before = usb.get_usbgpu_device()
      if before is None or before.speed_mbps < 5000 or not usb.is_current_usbgpu_firmware(before.product):
        raise PowerFault('single verified SuperSpeed bridge required')
      sample = usb.get_usbgpu_power_status(timeout_ms=20)
      after = usb.get_usbgpu_device()
      if sample is None or after != before:
        raise PowerFault('unstable bridge at startup')
      if bridge_power_uw(sample.voltage_mv, sample.current_ma, sample.fault, direct=direct) >= direct * 700_000 - 5_000_000:
        raise PowerFault('no startup headroom')
    except PowerFault:
      raise
    except Exception as exc:
      raise PowerFault('direct 12V preflight unavailable') from exc
    return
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
      raise PowerFault(f'late voltage sample {(finished-started)*1000:.1f}ms')
    if TRIP.exists() or (self.snapshot and not 0 <= finished - self.snapshot[0] < MAX_GAP):
      gap = finished - self.snapshot[0] if self.snapshot else 0.
      raise PowerFault(f'supply watchdog missed deadline {gap*1000:.1f}ms or already latched')
    # A slow graph cannot derate through the SMU until its next safe boundary.
    # On loss of reserve stop the worker, including during lat2v weight upload.
    if power >= self.direct * 700_000 - 5_000_000:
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
      trip(exc if isinstance(exc, PowerFault) else type(exc).__name__)


class NativeMonitor:
  # The same USB handle stays owned by this worker. No second enumeration,
  # no Python callback or GIL acquisition in the monitoring loop.
  def __init__(self, handle, direct):
    from openpilot.common.usbgpu_bus_lock import USBGPU_BUS_LOCK_PATH
    lib = ctypes.CDLL(str(Path(__file__).with_name('libchestnut_sample.so')))
    lib.chestnut_start.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
    lib.chestnut_latest.argtypes = [ctypes.POINTER(ctypes.c_int)] * 2
    lib.chestnut_latest.restype = ctypes.c_int64
    lib.chestnut_stop.restype = None
    lib.chestnut_begin_copy.restype = ctypes.c_int
    lib.chestnut_end_copy.restype = None
    self.lib = lib
    if lib.chestnut_start(handle, os.fsencode(TRIP), os.fsencode(USBGPU_BUS_LOCK_PATH), direct):
      raise PowerFault('native monitor startup failed')
    atexit.register(lib.chestnut_stop)

  @contextmanager
  def transfer_slot(self):
    if self.lib.chestnut_begin_copy():
      latch_trip()
      raise PowerFault('cannot reserve upload interval')
    try:
      yield
    finally:
      self.lib.chestnut_end_copy()

  def latest(self):
    mv, ma = ctypes.c_int(), ctypes.c_int()
    stamp = self.lib.chestnut_latest(ctypes.byref(mv), ctypes.byref(ma))
    if TRIP.exists() or not 0 < stamp <= time.monotonic_ns() or time.monotonic_ns() - stamp >= 50_000_000:
      raise PowerFault('stale native bridge sample')
    return mv.value, ma.value, False


class PowerGuard:
  """A trip is terminal for this worker. Only a new verified startup can re-arm it."""
  def __init__(self, cap, sample, read_cap, lower_cap, clock=time.monotonic, *, metrics=None, rating=None, meter=socket_sample, direct=None):
    self.direct = direct
    limit = MAX_PPT_W if direct is None else policy.DIRECT_PPT.get(direct, 0)
    if type(cap) is not int or not 0 < cap <= limit:
      raise PowerFault('invalid PPT request')
    self.cap = cap
    self.sample, self.read_cap, self.lower_cap, self.clock = sample, read_cap, lower_cap, clock
    self.metrics, self.rating, self.meter = metrics, rating, meter
    self.last_meter = None
    self.measured = {}
    self.tripped = False
    self.check_at = None
    self.last = None
    self.check()

  def check(self):
    try:
      self._check()
    except PowerFault:
      if self.direct is not None:
        latch_trip()
      raise

  def refresh_between_frames(self):
    # Refresh the once-per-second SMU tables early if they would otherwise
    # become due in the next frame. Pre/post checks remain authoritative.
    if self.direct and self.check_at is not None and self.clock() + .060 >= self.check_at:
      self.check_at = None
      self.check()

  def _check(self):
    if self.tripped:
      raise PowerFault('latched')
    self.tripped = True
    self.last = None
    try:
      start = self.clock()
      mv, ma, fault = self.sample()
      power = bridge_power_uw(mv, ma, fault, direct=self.direct)
      if not 0 <= self.clock() - start <= SAMPLE_TIMEOUT_MS / 1000:
        raise PowerFault('late voltage sample')
      derate = power >= (DERATE_UW if self.direct is None else self.direct * 700_000 - 10_000_000)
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
      if self.metrics is not None and (self.check_at is None or start >= self.check_at):
        hotspot, memory, average = self.metrics()
        # Provisional bench thresholds, not manufacturer thermal limits.
        if (not all(type(v) is int for v in (hotspot, memory, average)) or
            not 0 < hotspot < 90 or not 0 < memory < 90 or not 0 <= average <= self.cap):
          raise PowerFault('SMU power or thermal trip')
        derate |= max(hotspot, memory) >= 85
        self.measured = {'hotspot_c': hotspot, 'memory_c': memory, 'smu_avg_w': average}
      if derate and self.cap > DERATED_W:
        self.lower_cap(DERATED_W)
        self.cap, self.check_at = DERATED_W, None
      if self.check_at is None or start >= self.check_at:
        value = self.read_cap()
        if type(value) is not int or value != self.cap:
          raise PowerFault('PPT readback mismatch')
        self.check_at = start + 1.
      finished = self.clock()
      if not 0 <= finished - start <= .035:
        raise PowerFault('late power check')
      if reading is not None:
        reading.validate(round(finished*1e9), self.rating, self.last_meter)
        self.last_meter = reading
      self.last = {'bridge_mv': mv, 'bridge_w': round(power / 1e6, 2), 'ppt_w': self.cap, **self.measured, **socket}
      if self.direct is not None:
        self.last['direct_rating_w'] = self.direct
      self.tripped = False
    except PowerFault:
      raise
    except Exception as exc:
      raise PowerFault('monitor unavailable') from exc


def attach(device, cap):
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
        raise PowerFault(f'missing bridge response ({size})')
      mv, ma, fault = struct.unpack_from('<HhB', buf)
      return mv, ma, bool(fault)

    def read_cap():
      return smu._send_msg(smu.smu_mod.PPSMC_MSG_GetPptLimit, 0, read_back_arg=True, timeout=10)

    def lower_cap(watts):
      smu._send_msg(smu.smu_mod.PPSMC_MSG_SetPptLimit, watts, timeout=10)

    if policy.C4:
      direct = policy.direct_rating()
      if direct is None or not 0 < cap <= power_limit():
        raise PowerFault('unconfirmed direct power profile')
      from openpilot.common.chestnut_usb import get_usbgpu_device
      link = get_usbgpu_device()
      if not link or link.speed_mbps < 5000:
        raise PowerFault('lost USB bridge')
      monitor = NativeMonitor(usb.handle, direct)
      guard = PowerGuard(cap, monitor.latest, read_cap, lower_cap, metrics=lambda: smu_metrics(smu), direct=direct)
      guard.link_mbps = link.speed_mbps
      guard.transfer_slot = monitor.transfer_slot
      return guard
    return PowerGuard(cap, sample, read_cap, lower_cap, metrics=lambda: smu_metrics(smu), rating=socket_rating(), meter=socket_sample)
  except PowerFault:
    raise
  except Exception as exc:
    raise PowerFault('unsupported driver or bridge') from exc
