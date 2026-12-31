"""Battery, energy level and assisted distance for the service page.

Read-only towards the car. Distances are integrated from the measured speed and kept on the device.
"""
import datetime
import math
from pathlib import Path
import threading
import time

from openpilot.selfdrive.car import battery_level
from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json

KINDS = ('both', 'longitudinal', 'lateral')
MIN_TRIP = 100.       # m. Shorter moves do not replace the last trip.
MAX_GAP = 2.          # s between two speeds that may be joined
CONTROL_AGE = .5      # s
SAVE_INTERVAL = 30.
LIVE_AGE = 10.        # s
DAYS = 70             # days kept for the week overviews
CLOCK_SET = datetime.date(2025, 1, 1)  # before that the device does not know the time yet


def assisted(lat_active, long_active, enabled, stock_long):
  """Which assistance moves the car. With the car's own cruise, being engaged means it controls the speed."""
  longitudinal = long_active or (enabled and stock_long)
  return ('both' if lat_active else 'longitudinal') if longitudinal else 'lateral' if lat_active else None


def powertrain(cp):
  if cp.brand == 'hyundai':
    from opendbc.car.hyundai.values import HyundaiFlags
    if cp.flags & HyundaiFlags.EV:
      return 'electric'
    if cp.flags & HyundaiFlags.FCEV:
      return 'unknown'
    return 'hybrid' if cp.flags & HyundaiFlags.HYBRID else 'fuel'
  if cp.brand in ('tesla', 'rivian', 'body') or str(cp.transmissionType) == 'direct':
    return 'electric'
  return 'unknown' if cp.brand in ('', 'mock') else 'fuel'


def _distances(value):
  value = value if isinstance(value, dict) else {}
  def number(key):
    v = value.get(key)
    return float(v) if type(v) in (int, float) and math.isfinite(v) and v >= 0 else 0.
  return {key: number(key) for key in ('driven', *KINDS)}


def _days(value):
  result = {}
  for day, row in value.items() if isinstance(value, dict) else ():
    try:
      datetime.date.fromisoformat(day)
      numbers = {k: float(row[k]) for k in ('driven', 'assisted', 'seconds', 'trips')}
    except (ValueError, TypeError, KeyError):
      continue
    if all(math.isfinite(n) and n >= 0 for n in numbers.values()):
      result[day] = numbers
  return dict(sorted(result.items())[-DAYS:])


class DistanceLog:
  """Totals of all assisted driving, and the last trip. A trip lasts from starting the car to turning it off."""
  def __init__(self, path, today=datetime.date.today):
    self.path = Path(path)
    self.today = today
    saved = read_json(self.path)
    saved = saved if isinstance(saved, dict) else {}
    self.total = _distances(saved.get('total'))
    self.last = _distances(saved.get('last'))
    self.trip = _distances(saved.get('trip'))
    self.trip_id = saved.get('trip_id') if type(saved.get('trip_id')) is int else 0
    level = saved.get('level')
    self.level = float(level) if type(level) in (int, float) and 0 < level <= 1 else None
    self.car = saved.get('car') if isinstance(saved.get('car'), str) else ''
    self.days = _days(saved.get('days'))
    self.counted = saved.get('counted') is True  # the current trip is one of the day's trips
    self.previous = None
    self.dirty = False
    self.saved = -math.inf

  def session(self, started):
    """The start time identifies a trip, so a restarted server continues it. 0 means the car is off."""
    if started and started != self.trip_id:
      self._finish()
      self.trip, self.trip_id, self.counted, self.dirty = _distances(None), started, False, True
    elif not started and self.trip_id:
      self._finish()
      self.trip, self.trip_id, self.dirty = _distances(None), 0, True
      self.save()
    if not started:
      self.previous = None

  def _finish(self):
    if self.trip['driven'] >= MIN_TRIP:
      self.last = self.trip

  def add(self, stamp, speed, kind):
    if not math.isfinite(speed):
      self.previous = None
      return
    speed = abs(speed)
    if self.previous is not None:
      dt = stamp - self.previous[0]
      if dt <= 0:
        return
      if dt <= MAX_GAP:
        distance = dt * (speed + self.previous[1]) / 2
        for log in (self.trip, self.total):
          log['driven'] += distance
          if kind:
            log[kind] += distance
        self._count(dt, distance, kind)
        self.dirty |= distance > 0
    self.previous = (stamp, speed)

  def _count(self, dt, distance, kind):
    day = self.today()
    if day < CLOCK_SET or not distance:
      return
    row = self.days.setdefault(day.isoformat(), dict.fromkeys(('driven', 'assisted', 'seconds', 'trips'), 0.))
    row['driven'] += distance
    row['seconds'] += dt
    row['assisted'] += distance if kind else 0.
    if not self.counted and self.trip['driven'] >= MIN_TRIP:
      row['trips'] += 1
      self.counted = True
    while len(self.days) > DAYS:
      del self.days[min(self.days)]

  def week(self, back=0):
    """Monday to Sunday, this week or an earlier one. Seconds only count while the car moves."""
    today = self.today()
    monday = today - datetime.timedelta(days=today.weekday() + 7 * back)
    rows = []
    for i in range(7):
      day = (monday + datetime.timedelta(days=i)).isoformat()
      row = self.days.get(day, {})
      rows.append({'date': day, 'driven': round(row.get('driven', 0.) / 1000, 1), 'assisted': round(row.get('assisted', 0.) / 1000, 1),
                   'minutes': round(row.get('seconds', 0.) / 60), 'trips': int(row.get('trips', 0))})
    return rows

  def observe(self, car, level):
    if car and car != self.car:
      self.car, self.level, self.dirty = car, None, True
    if math.isfinite(level) and 0 < level <= 1 and (self.level is None or abs(level - self.level) >= .005):
      self.level, self.dirty = float(level), True

  def save(self, now=None):
    if not self.dirty or (now is not None and now - self.saved < SAVE_INTERVAL):
      return
    self.saved = time.monotonic() if now is None else now
    atomic_json(self.path, {'version': 1, 'total': self.total, 'last': self.last, 'trip': self.trip, 'trip_id': self.trip_id,
                            'level': self.level, 'car': self.car, 'days': self.days, 'counted': self.counted})
    self.dirty = False

  def snapshot(self):
    def km(value):
      return {'driven': round(value['driven'] / 1000, 2), 'assisted': round(sum(value[k] for k in KINDS) / 1000, 2),
              **{k: round(value[k] / 1000, 2) for k in KINDS}}
    current = self.trip['driven'] >= MIN_TRIP
    total = km(self.total)
    del total['driven']  # only assisted driving counts
    return {'last': km(self.trip if current else self.last), 'driving': current, 'total': total, 'week': self.week(), 'before': self.week(1)}


class VehicleInfo:
  def __init__(self, path):
    self.log = DistanceLog(path)
    self.battery_path = Path(path).with_name(battery_level.PATH.name)
    self.lock = threading.Lock()
    self.on_parked = []  # called from this thread when the car was turned off
    self.stop = threading.Event()
    self.thread = None
    self.volts, self.volts_at = None, -math.inf
    self.kind, self.stock_long, self.identity = 'unknown', False, ''

  def start(self):
    self.thread = threading.Thread(target=self._run, name='vehicle-info', daemon=True)
    self.thread.start()

  def close(self):
    self.stop.set()
    if self.thread is not None:
      self.thread.join(2)
    with self.lock:
      try:
        self.log.save()
      except OSError:
        pass

  def configure(self, raw):
    if not raw:
      return
    from openpilot.cereal import car
    with car.CarParams.from_bytes(raw) as cp:
      if cp.brand in ('', 'mock'):
        return
      self.kind, self.stock_long, self.identity = powertrain(cp), not cp.openpilotLongitudinalControl, str(cp.carFingerprint)

  def update(self, sm, now):
    if sm.updated['peripheralState'] and sm.valid['peripheralState']:
      volts = sm['peripheralState'].voltage / 1000
      if 5 < volts < 20:
        fresh = now - self.volts_at < LIVE_AGE
        self.volts = self.volts + .1 * (volts - self.volts) if fresh else volts
        self.volts_at = now
    if sm.updated['deviceState']:
      state = sm['deviceState']
      self.log.session(int(state.startedMonoTime) if state.started else 0)
    if sm.updated['carState'] and sm.valid['carState'] and self.log.trip_id:
      cs, cc = sm['carState'], sm['carControl']
      stamp = sm.logMonoTime['carState'] / 1e9
      live = sm.valid['carControl'] and abs(stamp - sm.logMonoTime['carControl'] / 1e9) < CONTROL_AGE
      self.log.add(stamp, cs.vEgo, assisted(cc.latActive, cc.longActive, cc.enabled, self.stock_long) if live else None)
      self.log.observe(self.identity, cs.fuelGauge)
    self.log.save(now)

  def _run(self):
    try:
      from openpilot.cereal import messaging
      from openpilot.common.params import Params
      params = Params()
      sm = messaging.SubMaster(['carState', 'carControl', 'deviceState', 'peripheralState'])
    except Exception:
      return  # not on a device
    configured = -math.inf
    while not self.stop.is_set():
      try:
        now = time.monotonic()
        if now - configured > 15:
          configured = now
          raw = params.get('CarParamsPersistent')
          with self.lock:
            self.configure(raw)
        sm.update(0)
        with self.lock:
          before = self.log.trip_id
          self.update(sm, now)
          driving = self.log.trip_id
        if before and not driving:
          for tell in self.on_parked:
            tell()
      except Exception:
        driving = False  # a full disk or damaged message must not end the thread
      self.stop.wait(.1 if driving else .5)

  def snapshot(self):
    with self.lock:
      live = time.monotonic() - self.volts_at < LIVE_AGE
      level = self.log.level if self.identity and self.identity == self.log.car else None
      # Asked once at the start of the car, so it is not a live value.
      asked, at_start = battery_level.saved(self.identity, self.battery_path) if level is None and self.kind == 'electric' else (False, None)
      level = at_start if asked else level
      # Read at the last start of this car, only what it answered
      details = battery_level.details(self.identity, self.battery_path) if self.identity else {}
      return {'powertrain': self.kind, 'voltage': round(self.volts, 1) if live else None, 'level_at_start': asked,
              'level': round(level * 100) if level is not None else None, 'at_start': details, 'distance': self.log.snapshot()}
