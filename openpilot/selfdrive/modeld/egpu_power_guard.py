"""In-worker Chestnut interlock. Bridge samples are not measurements at the vehicle socket."""
import ctypes
import json
import os
import stat
import struct
import time
import threading
from enum import Enum
from pathlib import Path
from typing import NamedTuple

from openpilot.common import device_inference as policy
from openpilot.common.device_inference import STANDARD_ONLY

MAX_PPT_W = 90  # independent-meter bench, separate from confirmed C4 direct supply
TRIP = Path('/dev/shm/carrot-chestnut-power-trip')
MAX_GAP = .050
DERATED_W = 85
MIN_MV = 11900
# Extra headroom before applying a new workload only. This is not the
# bridge cutoff or a claim about the rating of the vehicle socket.
SPRINGBOK_START_MV = MIN_MV + 500
START_SPREAD_MV = 200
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


def latch_trip(reason='power watchdog'):
  try:
    # Only the first observer records a cause. Keep the latch on write failure.
    fd = os.open(TRIP, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0), 0o600)
    try:
      os.write(fd, ('guard ' + reason[:96]).encode('ascii', 'replace'))
    finally:
      os.close(fd)
  except OSError:
    pass  # A full tmpfs must not prevent worker termination.


def save_trip_record():
  """Keep one bounded local diagnostic. This file is never used to authorize a load."""
  import tempfile
  try:
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(TRIP, flags)
    try:
      info = os.fstat(fd)
      if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 512:
        return
      line = os.read(fd, 513).decode('ascii').strip()
    finally:
      os.close(fd)
    if not line.isprintable() or not line.startswith(('guard ', 'bridge ')):
      return
    folder = policy.PROFILE.parent
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    f = tempfile.NamedTemporaryFile(dir=folder, delete=False)
    tmp = Path(f.name)
    try:
      with f:
        f.write(json.dumps(dict(time_ns=info.st_mtime_ns, fault=line)).encode())
      os.replace(tmp, folder/'last-trip.json')
    finally:
      tmp.unlink(missing_ok=True)
  except (OSError, ValueError):
    pass


def trip():
  # Sticky across worker/manager restarts, never persisted beyond this boot.
  latch_trip()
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
  if type(mv) is not int or not MIN_MV <= mv <= 16000:
    raise PowerFault('voltage outside qualified window')
  budget = BRIDGE_BUDGET_UW if direct is None else board_budget_uw(direct)
  # Never spend the current reserve by drawing more amps at lower voltages.
  if type(ma) is not int or ma <= 0 or max(mv, 12000 if direct else 0) * ma >= budget:
    raise PowerFault('current unavailable or bridge budget exhausted')
  return mv * ma


class Supply(Enum):
  # A GPU setting, never a claim about an upstream socket.
  STOCK = 100


def _direct_supply(springbok):
  direct = policy.direct_rating()
  if springbok and direct is None:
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


def wait_for_springbok_supply(sample, *, sleep=time.sleep, clock=time.monotonic):
  """Qualify idle or post-load supply. A hard fault never gets a retry."""
  # Wait longer than the native watchdog TTL between observations so
  # the same cached bridge reading cannot count twice.
  deadline = clock() + 1.
  window = []
  for _ in range(17):
    mv = sample()
    if type(mv) is not int or not MIN_MV <= mv <= 16000:
      raise PowerFault('voltage outside qualified window')
    if clock() > deadline:
      break
    window = (window + [mv])[-3:]
    if len(window) == 3 and min(window) >= SPRINGBOK_START_MV and max(window) - min(window) <= START_SPREAD_MV:
      return
    sleep(.060)
  raise PowerFault('unstable supply before Springbok warmup')


def check_springbok_warmup(guard):
  def read():
    guard.check()
    return guard.last['bridge_mv']
  wait_for_springbok_supply(read)


def configure_springbok_load():
  """Use the upstream 1.0 PPT in this worker only, respecting stricter supplies."""
  if not policy.C4:
    raise PowerFault('Springbok requires C4 Chestnut')
  direct = preflight(springbok=True)
  cap = min(Supply.STOCK.value, _ppt(direct))
  if not cap or 'AM_PERF_LEVEL' in os.environ or os.environ.get('AM_POWER_LIMIT', str(cap)) != str(cap):
    raise PowerFault('conflicting Springbok power profile')
  os.environ.setdefault('AM_POWER_LIMIT', str(cap))
  return cap, direct


def preflight(*, springbok=False):
  if STANDARD_ONLY:
    raise PowerFault('external compute disabled in standard device candidate')
  if policy.C4:
    from openpilot.common import chestnut_usb as usb
    direct = _direct_supply(springbok)
    if not _ppt(direct) or TRIP.exists():
      raise PowerFault('confirm the direct 12V socket rating or inspect the latched fault')
    try:
      before = usb.get_usbgpu_device()
      if before is None or before.speed_mbps < 5000 or not usb.is_current_usbgpu_firmware(before.product):
        raise PowerFault('single verified SuperSpeed bridge required')

      def read_supply():
        sample = usb.get_usbgpu_power_status(timeout_ms=20)
        if sample is None or usb.get_usbgpu_device() != before or TRIP.exists():
          raise PowerFault('unstable bridge at startup')
        if bridge_power_uw(sample.voltage_mv, sample.current_ma, sample.fault, direct=direct) >= board_budget_uw(direct) - 5_000_000:
          raise PowerFault('no startup headroom')
        return sample.voltage_mv

      if springbok:
        wait_for_springbok_supply(read_supply)
      else:
        read_supply()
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
    except Exception:
      trip()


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
    self.lib = ctypes.CDLL(str(Path(__file__).with_name('libchestnut_watch.so')))
    self.lib.chestnut_start.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p] + [ctypes.c_int]*4
    self.lib.chestnut_latest.argtypes = [ctypes.POINTER(ctypes.c_int)]*2
    if self.lib.chestnut_start(owner_usb_fd(link), self.lib.chestnut_status, os.fsencode(USBGPU_BUS_LOCK_PATH), os.fsencode(TRIP),
                               MIN_MV, board_budget_uw(direct) - 5_000_000, SAMPLE_TIMEOUT_MS, round(MAX_GAP*1000)):
      raise PowerFault('native watchdog unavailable')
    deadline = time.monotonic() + MAX_GAP
    while self._read() is None:
      if time.monotonic() >= deadline:
        raise PowerFault('watchdog startup timeout')
      time.sleep(.0005)

  def _read(self):
    mv, ma = ctypes.c_int(), ctypes.c_int()
    status = self.lib.chestnut_latest(ctypes.byref(mv), ctypes.byref(ma))
    return (mv.value, ma.value, False) if status == 1 else None

  def latest(self):
    sample = self._read()
    if sample is None or TRIP.exists():
      raise PowerFault('stale bridge watchdog')
    return sample


class PowerGuard:
  """A trip is terminal for this worker. Only a new verified startup can re-arm it."""
  def __init__(self, cap, sample, read_cap, lower_cap, clock=time.monotonic, *, metrics=None, rating=None, meter=socket_sample, direct=None):
    self.direct = direct
    limit = MAX_PPT_W if direct is None else _ppt(direct)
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
    except PowerFault as exc:
      if self.direct is not None:
        latch_trip(str(exc))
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
      if not 0 <= self.clock() - start <= SAMPLE_TIMEOUT_MS / 1000:
        raise PowerFault('late voltage sample')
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
      if self.direct is Supply.STOCK:
        self.last['stock'] = True
      elif self.direct is not None:
        self.last['direct_rating_w'] = self.direct
      self.tripped = False
    except PowerFault:
      raise
    except Exception as exc:
      raise PowerFault('monitor unavailable') from exc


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
      guard = PowerGuard(cap, monitor.latest, read_cap, lower_cap, metrics=lambda: smu_metrics(smu), direct=direct)
      guard.link_mbps = link.speed_mbps
      if expected_direct is not None:
        guard.phase = monitor.lib.chestnut_phase
        guard.phase.argtypes = [ctypes.c_int]
        guard.phase.restype = None
      if expected_direct is None:
        threading.Thread(target=monitor.run, name='chestnut-power', daemon=True).start()
      return guard
    return PowerGuard(cap, sample, read_cap, lower_cap, metrics=lambda: smu_metrics(smu), rating=socket_rating(), meter=socket_sample)
  except PowerFault:
    raise
  except Exception as exc:
    raise PowerFault('unsupported driver or bridge') from exc
