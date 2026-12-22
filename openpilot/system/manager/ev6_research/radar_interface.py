"""Isolated EV6 display experiment. No car interface or radarTracks publisher.

card.py may read the published rear_tracks and pass BCW-confirmed candidates
(rear_cluster_points) to the OEM cluster LR/RR slots; nothing here sends CAN.
"""
import json
import math
import os
import struct
from types import SimpleNamespace
from openpilot.system.manager.ev6_research.handoff import Handoff, NEAR
from openpilot.system.manager.ev6_research.rear_track import TTL
from openpilot.system.manager.ev6_research.sector_geometry import project_sector

SERVICE = "customReservedRawData0"
TAG = "EV6_XY_V1"
BASES = (0x270, 0x288)
SIDES = {base + i: side for base, side in zip(BASES, ("L", "R")) for i in range(8)}


# Same seven little-endian records as ev6_scan_v2.dbc. Byte 7 is not a sample.
OFFSETS = (3, 8, 12, 16, 20, 24, 28)


def scan_v2(data):
  return [struct.unpack_from("<HBB", data, offset) for offset in OFFSETS]


class RadarInterface:
  def __init__(self):
    self.rows = {}
    self.handoff = Handoff()
    self.last = None

  def update(self, event):
    if not event.valid:
      return None
    t = event.logMonoTime
    if self.last is not None and t < self.last:
      self.rows.clear()
      self.handoff = Handoff()
      self.last = None
    changed = False
    for frame in event.can:
      a = frame.address
      if a in (0x1ba, 0x1ea) or 0x180 <= a <= 0x184:
        self.handoff.observe(t, frame.src, a, frame.dat)
      if frame.src != 1 or a not in SIDES or len(frame.dat) != 32:
        continue
      scan = scan_v2(frame.dat)
      self.handoff.record_scan(t, SIDES[a], a - (BASES[0] if SIDES[a] == "L" else BASES[1]), scan)
      if a in NEAR:
        self.handoff.sector(t, NEAR[a], scan)
      # Legacy XY overlaps the second V2 record. Do not treat these as independent detections.
      raw, code, _ = scan[1]
      word = raw | (code << 16)
      x = (word & 2047) / 10
      y = (((word >> 11 & 4095) ^ 2048) - 2048) / 20
      shown = 0 < x <= 60 and abs(y) <= 25
      prev = self.rows.get(a)
      # A slot can switch objects. This is a range derivative only.
      rate = None
      if shown and prev and prev["shown"] and 20_000_000 <= t - prev["t"] <= 150_000_000:
        rate = round((x - prev["x"]) * 1e9 / (t - prev["t"]), 2)
      self.rows[a] = dict(id=a, side=SIDES[a], t=t, x=x, y=y, dxdt=rate, shown=shown, scan_v2=scan)
      changed = True
    if not changed or (self.last is not None and t - self.last < 40_000_000):
      return None
    self.last = t
    rows = [r for r in self.rows.values() if 0 <= t - r["t"] < TTL]
    tracks = {side: track.snapshot(t, self.handoff.bcw.get(side)) for side, track in self.handoff.tracks.items()}
    # raw is the C4 display median. Only the same-cycle sample shares the slot's geometry.
    for side, row in tracks.items():
      if row is not None:
        xy = project_sector(side, row["slot"], row["sample_raw"])
        if xy is not None:
          row.update(scan_x_est_m=round(xy[0], 3), scan_y_est_m=round(xy[1], 3))
        if side == "L":
          row["scan_zone"] = self.handoff.left_zone.snapshot(t, row)
    bcw_sides = {side: stamp is not None and 0 <= t - stamp < 150_000_000
                 for side, stamp in ((side, self.handoff.bcw.get(side)) for side in ("L", "R"))}
    return json.dumps(dict(schema=TAG, rows=rows, rear_tracks=tracks, bcw_sides=bcw_sides,
                           echo_1ea=self.handoff.echo_counts,
                           handoff_v2=self.handoff.recent(t)), separators=(",", ":")).encode()


def read_display(payload):
  points, minima = {}, {}
  try:
    doc = json.loads(payload)
    if doc["schema"] != TAG:
      return {}, {}, {}
    for row in doc["rows"]:
      a, t = row["id"], int(row["t"])
      if a not in SIDES:
        continue
      if row["shown"] and 0 < float(row["x"]) <= 60 and abs(float(row["y"])) <= 25:
        points[a] = t, (float(row["x"]), float(row["y"]))
      scan = row.get("scan_v2", [])
      if len(scan) == 7:
        values = [raw for raw, code, flag in scan if type(raw) is int and 0 < raw < 8000 and code != 13]
        if values:
          minima[a] = t, min(values) / 100
    tracks = doc.get("rear_tracks")
    return points, minima, tracks if isinstance(tracks, dict) or "rear_tracks" not in doc else {}
  except (TypeError, ValueError, KeyError, AttributeError, OverflowError, RecursionError):
    return {}, {}, {}


# Provisional cluster calibration: scan reflections sit ~0.5 m closer to ego
# than the corner-object centre the cluster icon is scaled for.
CLUSTER_CAL_M = 0.5
# BCW-only provisional entry (scan origin frame, before calibration): the
# OEM blind-spot warning confirms a vehicle rear-side seconds before the
# scan tracker can seed (far flag=2 returns are intermittent bursts above
# the seed raw cap). The icon enters far behind (calibrated -9.0 m) and
# drives forward continuously with increasing speed (see
# RearClusterSmoother nominal motion), blending into the scan track's
# XY + relative velocity when acquired, so it reads as a vehicle
# approaching from behind instead of one placed beside the ego car.
BCW_NOMINAL_X_M = -8.5
BCW_NOMINAL_Y_M = 2.8


def _cluster_point(track_id, x, y, nominal=False):
  # Deadband around the origin: hold the rear slot until clearly side-front,
  # so the icon does not flicker LR<->LF as x crosses zero.
  if -0.2 <= x <= 0.2:
    x = -0.2
  x = max(-25.5, min(x + (CLUSTER_CAL_M if x > 0 else -CLUSTER_CAL_M), 15.0))
  y = math.copysign(min(abs(y) + CLUSTER_CAL_M, 6.3), y)
  return SimpleNamespace(measured=True, trackId=track_id, radarSource="rearScan", dRel=x, yRel=y,
                         nominal=nominal)


def rear_cluster_points(tracks, bcw_sides=None):
  """BCW-confirmed rear-scan tracks as OEM cluster quadrant candidate points.

  State bcw/follow tracks pass front (x up to 15 m, for LF/RF handoff as the
  vehicle passes) and rear (x down to -25.5 m, LR/RR); lateral 1.4-9 m,
  clamped to the 6.3 m field limit so a second-lane track still moves the
  icon longitudinally instead of falling back to the nominal point.
  A side with fresh BCW but no usable track gets a nominal rear point so the
  cluster shows the vehicle for the whole BCW period, not only the last
  second before it reaches the side. Malformed input is skipped; this never
  raises on payload-shaped input.
  """
  if not isinstance(tracks, dict):
    tracks = {}
  if not isinstance(bcw_sides, dict):
    bcw_sides = {}
  points = []
  for side, track_id in (("L", 2000), ("R", 2001)):
    row = tracks.get(side)
    point = None
    if isinstance(row, dict) and row.get("state") in ("bcw", "follow"):
      x, y = row.get("scan_x_est_m"), row.get("scan_y_est_m")
      if type(x) in (int, float) and type(y) in (int, float):
        x, y = float(x), float(y)
        if (math.isfinite(x) and math.isfinite(y) and -25.5 <= x <= 15.0
            and 1.4 <= abs(y) <= 9.0 and (side == "L") == (y > 0)):
          point = _cluster_point(track_id, x, y)
    if point is None and bcw_sides.get(side) is True:
      point = _cluster_point(track_id, BCW_NOMINAL_X_M,
                             BCW_NOMINAL_Y_M if side == "L" else -BCW_NOMINAL_Y_M, nominal=True)
    if point is not None:
      points.append(point)
  return tuple(points)


class RearClusterSmoother:
  """Continuous-motion smoothing for rearScan cluster points (calibrated dRel/yRel).

  The OEM cluster icon should glide forward like the factory display, not
  pop in at a fixed rear position and jump. Per side this runs an
  alpha-beta filter: relative velocity vx is estimated from the scan
  track's x progression, the output position is extrapolated by vx*dt
  between payload frames (card calls output() every loop), and each new
  measurement corrects the prediction gently with a per-frame correction
  cap, so nominal -> track acquisition blends over ~0.5 s instead of
  snapping. The BCW nominal point enters far behind (calibrated -9.0 m)
  and drives forward with gentle acceleration until the track takes over.
  Quadrant hysteresis (clearly across |dRel| >= 1.1 m for 2
  consecutive payload frames, and the filtered position past the deadband)
  keeps the LR<->LF handoff from flickering; a velocity-driven crossing
  switches once clearly across. Dropouts hold the extrapolated point for
  0.3 s, or up to 1.0 s while a passing vehicle (vx > 0.5 m/s, predicted
  x within the front cap) bridges follow expiry to corner takeover.
  """

  SWITCH_M = 1.1          # calibrated |dRel| that counts as clearly across
  SWITCH_FRAMES = 2       # consecutive clear frames before quadrant switch
  K_POS = 0.45            # position correction weight per measurement
  K_VEL = 0.03            # velocity correction weight (beta / dt scaled)
  MAX_CORRECTION_M = 0.45  # per-frame correction cap: blend, never snap
  SNAP_M = 7.0            # genuinely new track jump that resets instead
  HOLD_S = 0.3            # dropout hold window
  FRONT_HOLD_S = 1.0      # extrapolated hold bridging to corner takeover
  MIN_ABS_X = 0.4         # just outside the opendbc |x| >= 0.3 gate
  VX_MIN, VX_MAX = -10.0, 15.0
  NOMINAL_ENTRY_VX = 0.6   # nominal entry speed from far behind (m/s)
  NOMINAL_ACCEL = 0.32     # nominal forward acceleration (m/s^2)
  NOMINAL_VX_MAX = 2.6     # nominal speed cap before track acquires
  NOMINAL_CAP_X = -1.2     # nominal drive stops before the side position
  NOMINAL_FRONT_CAP_X = 1.5  # nominal mode never extrapolates far front

  def __init__(self):
    self._state = {}  # trackId -> dict(sign, pending, x, y, vx, nominal, t_meas, t_state)

  def clear(self):
    self._state.clear()

  def _reset(self, track_id, point, t):
    nominal = bool(getattr(point, "nominal", False))
    state = dict(sign=1 if point.dRel > 0 else -1, pending=0,
                 x=float(point.dRel), y=float(point.yRel),
                 vx=self.NOMINAL_ENTRY_VX if nominal else 0.0,
                 nominal=nominal,
                 nominal_cap=self.NOMINAL_CAP_X if nominal else self.NOMINAL_FRONT_CAP_X,
                 nominal_since=t if nominal else None,
                 t_meas=t, t_state=t)
    self._state[track_id] = state
    return state

  def _predict_x(self, state, t):
    dt = max(0.0, t - state["t_state"])
    if state["nominal"]:
      cap = state["nominal_cap"]
      if state["x"] >= cap or dt == 0:
        return state["x"]
      if cap != self.NOMINAL_CAP_X:
        # Track lost near the side: creep forward at the decayed speed.
        return min(state["x"] + min(state["vx"], 0.8) * dt, cap)
      # Gradual entry: accelerate from the entry speed toward the cap,
      # like a vehicle closing in from far behind.
      v0, a, vmax = state["vx"], self.NOMINAL_ACCEL, self.NOMINAL_VX_MAX
      t_accel = max(0.0, (vmax - v0) / a) if a > 0 else float("inf")
      if dt <= t_accel:
        dist = v0 * dt + 0.5 * a * dt * dt
      else:
        dist = v0 * t_accel + 0.5 * a * t_accel * t_accel + vmax * (dt - t_accel)
      return min(state["x"] + dist, cap)
    # Slight velocity decay while extrapolating without measurements.
    tau = 2.0
    return state["x"] + state["vx"] * tau * (1.0 - math.exp(-dt / tau)) if dt > 0 else state["x"]

  def _advance(self, state, t):
    dt = max(0.0, t - state["t_state"])
    state["x"] = self._predict_x(state, t)
    if state["nominal"] and state["nominal_cap"] == self.NOMINAL_CAP_X and state["x"] < self.NOMINAL_CAP_X:
      state["vx"] = min(state["vx"] + self.NOMINAL_ACCEL * dt, self.NOMINAL_VX_MAX)
    state["t_state"] = t

  def _hold_limit(self, state, t):
    if (not state["nominal"] and state["vx"] > 0.5
        and -3.0 < self._predict_x(state, t) <= 15.0):
      return self.FRONT_HOLD_S
    return self.HOLD_S

  def _measure(self, state, point, t):
    dt = t - state["t_state"]
    self._advance(state, t)
    state["y"] += 0.5 * (point.yRel - state["y"])
    state["t_meas"] = t
    if getattr(point, "nominal", False):
      if not state["nominal"]:
        if state["x"] > 3.0:
          # Tracked vehicle already well front and gone; BCW now refers to
          # a vehicle behind again. Restart from the nominal point.
          self._reset(point.trackId, point, t)
          return
        # Track lost but BCW still on: keep the current position and let
        # velocity decay toward the nominal drift instead of snapping back.
        state["nominal"] = True
        state["nominal_cap"] = self.NOMINAL_FRONT_CAP_X
        state["nominal_since"] = t
        state["vx"] = max(self.NOMINAL_ENTRY_VX, state["vx"] * 0.7)
      elif (state["nominal_cap"] == self.NOMINAL_FRONT_CAP_X
            and state["x"] > self.NOMINAL_FRONT_CAP_X
            and t - state["nominal_since"] > 1.5):
        # Front position held on BCW alone too long: it is a different
        # vehicle behind now, restart from the nominal point.
        self._reset(point.trackId, point, t)
      return
    was_nominal = state["nominal"]
    state["nominal"] = False
    innovation = point.dRel - state["x"]
    correction = max(-self.MAX_CORRECTION_M,
                     min(self.K_POS * innovation, self.MAX_CORRECTION_M))
    state["x"] += correction
    if dt > 0.01:
      dvx = self.K_VEL / max(dt, 0.04) * innovation
      state["vx"] = max(self.VX_MIN, min(state["vx"] + max(-0.35, min(dvx, 0.35)), self.VX_MAX))
    if was_nominal and state["vx"] < self.NOMINAL_ENTRY_VX:
      state["vx"] = self.NOMINAL_ENTRY_VX
    # Quadrant hysteresis on measurements: clearly across for 3 frames and
    # the filtered position across zero before the slot switches.
    clear_opposite = (point.dRel > 0) != (state["sign"] > 0) and abs(point.dRel) >= self.SWITCH_M
    state["pending"] = state["pending"] + 1 if clear_opposite else 0
    if (state["pending"] >= self.SWITCH_FRAMES and (state["x"] > 0) != (state["sign"] > 0)
        and abs(state["x"]) >= self.MIN_ABS_X):
      state["sign"] = -state["sign"]
      state["pending"] = 0

  def update(self, points, t):
    """Feed one payload frame of measurements at monotonic time t (seconds)."""
    for point in points:
      state = self._state.get(point.trackId)
      expired = state is not None and t - state["t_meas"] > self._hold_limit(state, t)
      jump = (state is not None and not expired
              and abs(point.dRel - self._predict_x(state, t)) > self.SNAP_M
              and not getattr(point, "nominal", False) and not state["nominal"])
      if state is None or expired or jump:
        self._reset(point.trackId, point, t)
      else:
        self._measure(state, point, t)
    return self.output(t)

  def output(self, t):
    """Extrapolated points at time t; call every card loop for continuity."""
    out = []
    for track_id in sorted(self._state):
      state = self._state[track_id]
      if t - state["t_meas"] > self._hold_limit(state, t):
        continue
      x = self._predict_x(state, t)
      # Velocity-driven crossing is monotonic: switch just past the
      # deadband so the icon does not jump from the rear clamp to a far
      # front position when the slot finally switches.
      if state["sign"] < 0 and x >= 0.5 and state["vx"] > 0:
        state["sign"], state["pending"] = 1, 0
      elif state["sign"] > 0 and x <= -0.5 and state["vx"] < 0:
        state["sign"], state["pending"] = -1, 0
      x = max(x, self.MIN_ABS_X) if state["sign"] > 0 else min(x, -self.MIN_ABS_X)
      x = max(-25.5, min(x, 15.0))
      y = math.copysign(min(abs(state["y"]), 6.3), state["y"])
      out.append(SimpleNamespace(measured=True, trackId=track_id, radarSource="rearScan",
                                 dRel=x, yRel=y, vRel=state["vx"], yvRel=0.0,
                                 nominal=state["nominal"]))
    # Drop expired sides so a returning point starts fresh.
    for track_id in [tid for tid, s in self._state.items()
                     if t - s["t_meas"] > self._hold_limit(s, t)]:
      del self._state[track_id]
    return tuple(out)


def rear_radar_track_points(rear_points):
  """Smoothed rearScan points safe to publish as radarTracks.

  Only real scan-track-derived points: the BCW nominal point is display
  fiction for the OEM cluster and must not enter radarTracks/radard.
  """
  out = []
  for point in rear_points or ():
    if getattr(point, "nominal", False):
      continue
    x, y, vx = point.dRel, point.yRel, getattr(point, "vRel", 0.0)
    if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(vx)):
      continue
    out.append(point)
  return tuple(out)


CORNER_SOURCES = ("corner180", "corner235", "corner430")


class CornerClusterSmoother:
  """Continuous-motion smoothing for corner-radar cluster points.

  Same XY + relative-velocity model as RearClusterSmoother, per corner
  object (source, trackId): position is extrapolated by vx*dt every card
  loop, so a vehicle passing ego glides forward and a vehicle ego
  overtakes glides smoothly backward through the side into the rear
  quadrant instead of vanishing alongside. vx comes from the radar
  point's vRel when present (DBC relative speed), blended with the
  alpha-beta estimate from XY progression; vy likewise from yvRel.
  A newly seen object near the ego car enters gradually: offset a few
  metres opposite its motion (behind for a passing vehicle, ahead for
  an overtaken one) and blend into the measured XY over ~0.5-1.0 s
  rather than popping in at its final spot. Measurement loss holds the
  extrapolated point briefly (1.0 s while moving through the display
  range, else 0.3 s), then expires. Display only; never raises on
  malformed points.
  """

  SWITCH_M = 1.1
  SWITCH_FRAMES = 2
  K_POS = 0.5
  K_VEL = 0.03
  MAX_CORRECTION_MPS = 6.0   # measurement correction rate cap (blend)
  SNAP_M = 7.0
  HOLD_S = 0.3
  MOVING_HOLD_S = 1.0
  MIN_ABS_X = 0.31  # just outside the opendbc corner |x| > 0.2 gate
  VX_MIN, VX_MAX = -15.0, 15.0
  VY_MAX = 3.0
  ENTRY_OFFSET_M = 2.0       # gradual-entry offset opposite the motion
  ENTRY_NEAR_M = 3.5         # only offset when first seen alongside
  X_MIN, X_MAX = -25.5, 60.0

  def __init__(self):
    self._state = {}  # (source, trackId) -> dict(sign, pending, x, y, vx, vy, t_meas, t_state)

  def clear(self):
    self._state.clear()

  @staticmethod
  def _finite(value, limit):
    try:
      value = float(value)
    except (TypeError, ValueError):
      return None
    return value if math.isfinite(value) and abs(value) <= limit else None

  def _valid(self, point):
    try:
      source = str(point.radarSource)
      track_id = int(point.trackId)
      x, y = float(point.dRel), float(point.yRel)
    except (AttributeError, TypeError, ValueError, OverflowError):
      return None
    if (source not in CORNER_SOURCES or track_id < 1000 or not getattr(point, "measured", False)
        or not math.isfinite(x) or not math.isfinite(y)
        or not self.X_MIN <= x <= self.X_MAX or not 1.4 <= abs(y) <= 6.3):
      return None
    vx = self._finite(getattr(point, "vRel", None), 20.0)
    vy = self._finite(getattr(point, "yvRel", None), 5.0)
    return source, track_id, x, y, vx, vy

  def _reset(self, key, x, y, vx, vy, t):
    # Gradual appearance: start offset opposite the direction of travel
    # so the icon drives into place instead of popping in alongside.
    start_x = x
    if vx is not None and abs(x) <= self.ENTRY_NEAR_M and abs(vx) > 0.5:
      start_x = x - math.copysign(self.ENTRY_OFFSET_M, vx)
    state = dict(sign=1 if start_x > 0 else -1, pending=0,
                 x=start_x, y=y,
                 vx=max(self.VX_MIN, min(vx, self.VX_MAX)) if vx is not None else 0.0,
                 vy=max(-self.VY_MAX, min(vy, self.VY_MAX)) if vy is not None else 0.0,
                 t_meas=t, t_state=t)
    self._state[key] = state
    return state

  def _predict(self, state, t):
    dt = max(0.0, t - state["t_state"])
    if dt == 0:
      return state["x"], state["y"]
    tau = 2.0
    decay = tau * (1.0 - math.exp(-dt / tau))
    return state["x"] + state["vx"] * decay, state["y"] + state["vy"] * decay

  def _hold_limit(self, state, t):
    x, _ = self._predict(state, t)
    if abs(state["vx"]) > 0.5 and self.X_MIN <= x <= 15.0:
      return self.MOVING_HOLD_S
    return self.HOLD_S

  def _measure(self, state, x, y, vx, vy, t):
    dt = t - state["t_state"]
    state["x"], state["y"] = self._predict(state, t)
    state["t_state"] = t
    state["t_meas"] = t
    innovation = x - state["x"]
    cap = max(0.02, self.MAX_CORRECTION_MPS * max(dt, 0.0))
    state["x"] += max(-cap, min(self.K_POS * innovation, cap))
    state["y"] += 0.5 * (y - state["y"])
    if vx is not None:
      state["vx"] += 0.5 * (max(self.VX_MIN, min(vx, self.VX_MAX)) - state["vx"])
    elif dt > 0.01:
      dvx = self.K_VEL / max(dt, 0.04) * innovation
      state["vx"] += max(-0.35, min(dvx, 0.35))
    state["vx"] = max(self.VX_MIN, min(state["vx"], self.VX_MAX))
    if vy is not None:
      state["vy"] += 0.5 * (max(-self.VY_MAX, min(vy, self.VY_MAX)) - state["vy"])
    clear_opposite = (x > 0) != (state["sign"] > 0) and abs(x) >= self.SWITCH_M
    state["pending"] = state["pending"] + 1 if clear_opposite else 0
    # Velocity-confirmed crossing switches on the first clear frame so
    # the icon does not plateau at the deadband clamp while passing.
    velocity_crossing = (state["pending"] >= 1 and abs(state["vx"]) > 0.5
                         and (state["vx"] > 0) == (x > 0))
    if ((state["pending"] >= self.SWITCH_FRAMES or velocity_crossing)
        and (state["x"] > 0) != (state["sign"] > 0)
        and abs(state["x"]) >= self.MIN_ABS_X):
      state["sign"] = -state["sign"]
      state["pending"] = 0

  def update(self, points, t):
    """Feed one radar frame of corner measurements at monotonic time t."""
    for point in points or ():
      valid = self._valid(point)
      if valid is None:
        continue
      source, track_id, x, y, vx, vy = valid
      key = (source, track_id)
      state = self._state.get(key)
      expired = state is not None and t - state["t_meas"] > self._hold_limit(state, t)
      jump = (state is not None and not expired
              and abs(x - self._predict(state, t)[0]) > self.SNAP_M)
      if state is None or expired or jump:
        self._reset(key, x, y, vx, vy, t)
      else:
        self._measure(state, x, y, vx, vy, t)
    return self.output(t)

  def output(self, t):
    """Extrapolated corner points at time t; call every card loop."""
    out = []
    for key in sorted(self._state):
      state = self._state[key]
      if t - state["t_meas"] > self._hold_limit(state, t):
        continue
      x, y = self._predict(state, t)
      if state["sign"] < 0 and x >= self.MIN_ABS_X and state["vx"] > 0.5:
        state["sign"], state["pending"] = 1, 0
      elif state["sign"] > 0 and x <= -self.MIN_ABS_X and state["vx"] < -0.5:
        state["sign"], state["pending"] = -1, 0
      x = max(x, self.MIN_ABS_X) if state["sign"] > 0 else min(x, -self.MIN_ABS_X)
      x = max(self.X_MIN, min(x, self.X_MAX))
      if not 1.4 <= abs(y) <= 6.3:
        continue
      source, track_id = key
      out.append(SimpleNamespace(measured=True, trackId=track_id, radarSource=source,
                                 dRel=x, yRel=y, vRel=state["vx"], yvRel=state["vy"]))
    for key in [k for k, s in self._state.items() if t - s["t_meas"] > self._hold_limit(s, t)]:
      del self._state[key]
    return tuple(out)



SIDE_LANE_STATES = ("none", "approaching", "passing", "alongside", "falling_behind", "leaving")


class SideLaneTracker:
  """One fused adjacent-lane track per side (L/R) with driving state.

  Rear-scan (0x270/0x288) and corner-radar measurements of the same
  vehicle are associated per side and fused into a single trajectory
  (x, y, vx, vy, bounded ~3 s history, short prediction) instead of two
  sources displaying independently. The driving state describes the
  vehicle relative to ego: approaching (rear, closing), passing
  (alongside, moving forward), alongside (pacing beside ego),
  falling_behind (ego overtaking it, sliding rearward), leaving
  (exiting the display range), none. Transitions use enter/exit
  hysteresis plus a dwell time so the state does not flap.

  Association: a corner object on the same side within the gating
  distance of the rear-scan point is the same vehicle; fusion weights
  corner XY/vRel above scan (corner object centre is better calibrated,
  scan fills the rear blind zone). Without a scan point, the nearest
  adjacent-lane corner object becomes the side track (overtaken
  vehicle); other corner objects stay ordinary points. One fused point
  per side feeds the OEM cluster; radarTracks injection uses the fused
  point (single trackId 2000/2001) only when a real scan measurement
  contributes -- the BCW nominal point and corner-only tracks are never
  injected (nominal is display fiction, corner objects are already in
  radarTracks). Display only; never raises on malformed points.
  """

  GATE_DX_M = 4.0         # association gate vs rear-scan point
  GATE_DY_M = 2.5
  LANE_Y_MAX = 4.5        # adjacent-lane lateral for corner-only tracks
  X_MIN, X_MAX = -25.5, 15.0
  MIN_ABS_X = 0.4
  VX_MIN, VX_MAX = -15.0, 15.0
  VY_MAX = 3.0
  K_POS = 0.6
  CORRECTION_MPS = 8.0    # measurement correction rate cap (blend)
  SNAP_M = 7.0
  HOLD_S = 0.3
  MOVING_HOLD_S = 1.0
  HISTORY_S = 3.0
  STATE_DWELL_S = 0.2
  W_CORNER, W_SCAN = 1.0, 0.6

  def __init__(self):
    self._tracks = {}  # side -> state dict

  def clear(self):
    self._tracks.clear()

  @staticmethod
  def _valid(point, sources):
    try:
      source = str(point.radarSource)
      x, y = float(point.dRel), float(point.yRel)
      vx = float(getattr(point, "vRel", 0.0) or 0.0)
      vy = float(getattr(point, "yvRel", 0.0) or 0.0)
    except (AttributeError, TypeError, ValueError, OverflowError):
      return None
    if (source not in sources or not getattr(point, "measured", False)
        or not all(math.isfinite(v) for v in (x, y, vx, vy))
        or not 1.4 <= abs(y) <= 6.3):
      return None
    return SimpleNamespace(source=source, x=x, y=y, vx=vx, vy=vy,
                           nominal=bool(getattr(point, "nominal", False)),
                           raw=point)

  def _predict(self, tr, t):
    dt = max(0.0, t - tr["t_state"])
    if dt == 0:
      return tr["x"], tr["y"]
    decay = 2.0 * (1.0 - math.exp(-dt / 2.0))
    return tr["x"] + tr["vx"] * decay, tr["y"] + tr["vy"] * decay

  def _hold_limit(self, tr, t):
    x, _ = self._predict(tr, t)
    if abs(tr["vx"]) > 0.5 and self.X_MIN <= x <= self.X_MAX:
      return self.MOVING_HOLD_S
    return self.HOLD_S

  def _desired_state(self, tr):
    x, vx, cur = tr["x"], tr["vx"], tr["state"]
    # Hysteresis: exit thresholds are looser than enter thresholds.
    closing = vx > (0.3 if cur in ("approaching", "passing") else 0.5)
    falling = vx < (-0.3 if cur == "falling_behind" else -0.5)
    if (x < -12.0 and falling) or (x > 12.0 and closing):
      return "leaving"
    if falling and x <= 6.0:
      return "falling_behind"
    if closing:
      if x < -2.5:
        return "approaching"
      if x <= 3.5:
        return "passing"
      return "leaving"  # passed ego and pulling away front
    if abs(x) <= 3.5:
      return "alongside"
    return cur if cur != "none" else ("approaching" if x < 0 else "alongside")

  def _update_state(self, tr, t):
    desired = self._desired_state(tr)
    if desired == tr["state"]:
      tr["pending_state"], tr["pending_since"] = None, None
      return
    if tr["state"] == "none":
      tr["state"] = desired
      tr["pending_state"], tr["pending_since"] = None, None
      return
    if tr["pending_state"] != desired:
      tr["pending_state"], tr["pending_since"] = desired, t
    elif t - tr["pending_since"] >= self.STATE_DWELL_S:
      tr["state"] = desired
      tr["pending_state"], tr["pending_since"] = None, None

  def _new_track(self, side, meas, t):
    x = sum(m.x * m.w for m in meas) / sum(m.w for m in meas)
    y = sum(m.y * m.w for m in meas) / sum(m.w for m in meas)
    vx = sum(m.vx * m.w for m in meas) / sum(m.w for m in meas)
    vy = sum(m.vy * m.w for m in meas) / sum(m.w for m in meas)
    tr = dict(side=side, sign=1 if x > 0 else -1, x=x, y=y,
              vx=max(self.VX_MIN, min(vx, self.VX_MAX)),
              vy=max(-self.VY_MAX, min(vy, self.VY_MAX)),
              state="none", pending_state=None, pending_since=None,
              nominal=all(m.nominal for m in meas),
              sources=tuple(sorted({m.source for m in meas})),
              scan=any(m.source == "rearScan" and not m.nominal for m in meas),
              born=t, t_meas=t, t_state=t, history=[(t, x, y)])
    self._tracks[side] = tr
    self._update_state(tr, t)
    return tr

  def _measure(self, tr, meas, t):
    dt = t - tr["t_state"]
    tr["x"], tr["y"] = self._predict(tr, t)
    tr["t_state"] = tr["t_meas"] = t
    wsum = sum(m.w for m in meas)
    mx = sum(m.x * m.w for m in meas) / wsum
    my = sum(m.y * m.w for m in meas) / wsum
    mvx = sum(m.vx * m.w for m in meas) / wsum
    mvy = sum(m.vy * m.w for m in meas) / wsum
    innovation = mx - tr["x"]
    cap = max(0.05, self.CORRECTION_MPS * max(dt, 0.0))
    tr["x"] += max(-cap, min(self.K_POS * innovation, cap))
    tr["y"] += 0.5 * (my - tr["y"])
    tr["vx"] += 0.5 * (max(self.VX_MIN, min(mvx, self.VX_MAX)) - tr["vx"])
    if dt > 0.01:
      dvx = 0.03 / max(dt, 0.04) * innovation
      tr["vx"] += max(-0.2, min(dvx, 0.2))
    tr["vx"] = max(self.VX_MIN, min(tr["vx"], self.VX_MAX))
    tr["vy"] = max(-self.VY_MAX, min(tr["vy"] + 0.5 * (mvy - tr["vy"]), self.VY_MAX))
    tr["nominal"] = all(m.nominal for m in meas)
    tr["sources"] = tuple(sorted({m.source for m in meas}))
    tr["scan"] = any(m.source == "rearScan" and not m.nominal for m in meas)
    # Quadrant hysteresis: switch only clearly across, like the smoothers.
    if tr["sign"] < 0 and tr["x"] >= 0.5 and tr["vx"] > 0:
      tr["sign"] = 1
    elif tr["sign"] > 0 and tr["x"] <= -0.5 and tr["vx"] < 0:
      tr["sign"] = -1
    if not tr["history"] or t - tr["history"][-1][0] >= 0.04:
      tr["history"].append((t, tr["x"], tr["y"]))
    tr["history"] = [h for h in tr["history"] if t - h[0] <= self.HISTORY_S]
    self._update_state(tr, t)

  def update(self, rear_points, corner_points, t):
    """Fuse one card loop of smoothed rear + corner points at time t.

    Returns (cluster_points, radar_points, consumed_corner_ids):
    one fused point per side for the OEM cluster, fused points safe for
    radarTracks injection (real scan contributing, never nominal), and
    id()s of corner points absorbed into a fused track (caller drops
    them from the ordinary point list to avoid double display).
    """
    rear = {}
    for point in rear_points or ():
      m = self._valid(point, ("rearScan",))
      if m is not None and self.X_MIN <= m.x <= self.X_MAX:
        rear["L" if m.y > 0 else "R"] = m
    corners = {"L": [], "R": []}
    for point in corner_points or ():
      m = self._valid(point, CORNER_SOURCES)
      if m is not None:
        corners["L" if m.y > 0 else "R"].append(m)

    cluster, radar, consumed = [], [], set()
    for side in ("L", "R"):
      scan = rear.get(side)
      candidates = [m for m in corners[side] if self.X_MIN <= m.x <= self.X_MAX]
      chosen = None
      if scan is not None and not scan.nominal:
        near = [m for m in candidates
                if abs(m.x - scan.x) <= self.GATE_DX_M and abs(m.y - scan.y) <= self.GATE_DY_M]
        if near:
          chosen = min(near, key=lambda m: (m.x - scan.x) ** 2 + (m.y - scan.y) ** 2)
      elif scan is None:
        lane = [m for m in candidates if abs(m.y) <= self.LANE_Y_MAX]
        if lane:
          chosen = min(lane, key=lambda m: abs(m.x))
      meas = []
      if scan is not None:
        scan.w = self.W_SCAN
        meas.append(scan)
      if chosen is not None:
        chosen.w = self.W_CORNER
        meas.append(chosen)
        consumed.add(id(chosen.raw))

      tr = self._tracks.get(side)
      if meas:
        mx = sum(m.x * m.w for m in meas) / sum(m.w for m in meas)
        expired = tr is not None and t - tr["t_meas"] > self._hold_limit(tr, t)
        jump = (tr is not None and not expired
                and abs(mx - self._predict(tr, t)[0]) > self.SNAP_M
                and not all(m.nominal for m in meas) and not tr["nominal"])
        # Tracked vehicle well front and gone, BCW now refers to a vehicle
        # behind again: restart from the nominal entry instead of blending
        # the fused track slowly back through the ego car.
        nominal_restart = (tr is not None and not expired and all(m.nominal for m in meas)
                           and self._predict(tr, t)[0] > 3.0)
        jump = jump or nominal_restart
        if tr is None or expired or jump:
          tr = self._new_track(side, meas, t)
        else:
          self._measure(tr, meas, t)
      elif tr is not None and t - tr["t_meas"] > self._hold_limit(tr, t):
        del self._tracks[side]
        tr = None
      if tr is None:
        continue
      point = self._point(tr, t)
      if point is not None:
        cluster.append(point)
        if tr["scan"] and not tr["nominal"]:
          radar.append(point)
    return tuple(cluster), tuple(radar), consumed

  def _point(self, tr, t):
    x, y = self._predict(tr, t)
    if tr["sign"] < 0 and x >= 0.5 and tr["vx"] > 0:
      tr["sign"] = 1
    elif tr["sign"] > 0 and x <= -0.5 and tr["vx"] < 0:
      tr["sign"] = -1
    x = max(x, self.MIN_ABS_X) if tr["sign"] > 0 else min(x, -self.MIN_ABS_X)
    x = max(self.X_MIN, min(x, self.X_MAX))
    y = math.copysign(min(abs(y), 6.3), y)
    if abs(y) < 1.4:
      return None
    source = "rearScan" if "rearScan" in tr["sources"] else tr["sources"][0]
    return SimpleNamespace(measured=True, trackId=2000 if tr["side"] == "L" else 2001,
                           radarSource=source, dRel=x, yRel=y,
                           vRel=tr["vx"], yvRel=tr["vy"], nominal=tr["nominal"],
                           side_lane_state=tr["state"])

  def snapshot(self, t):
    """Debug/C4 view: per-side state, XY, velocity, history, prediction."""
    out = {}
    for side in ("L", "R"):
      tr = self._tracks.get(side)
      if tr is None or t - tr["t_meas"] > self._hold_limit(tr, t):
        out[side] = dict(state="none")
        continue
      x, y = self._predict(tr, t)
      prediction = []
      for horizon in (0.5, 1.0):
        decay = 2.0 * (1.0 - math.exp(-horizon / 2.0))
        prediction.append((round(x + tr["vx"] * decay, 2), round(y + tr["vy"] * decay, 2)))
      out[side] = dict(state=tr["state"], x=round(x, 2), y=round(y, 2),
                       vx=round(tr["vx"], 2), vy=round(tr["vy"], 2),
                       age_s=round(t - tr["born"], 2),
                       meas_age_s=round(t - tr["t_meas"], 3),
                       sources=list(tr["sources"]), nominal=tr["nominal"],
                       quality=0.0 if tr["nominal"] else (1.0 if len(tr["sources"]) > 1 else 0.6),
                       history=[(round(h[0] - t, 2), round(h[1], 2), round(h[2], 2))
                                for h in tr["history"]],
                       prediction=prediction)
    return out


def read_rear_cluster(payload, smoother=None, t=0.0):
  """Cluster points from one EV6_XY_V1 payload; () on any malformed input.

  With a RearClusterSmoother and monotonic time t, points get continuous-
  motion smoothing across payload frames (velocity extrapolation, nominal
  drift, blend, quadrant hysteresis, dropout hold). Malformed payloads
  clear the smoother so no stale icon is extrapolated.
  """
  try:
    doc = json.loads(payload)
    if not isinstance(doc, dict) or doc.get("schema") != TAG:
      raise ValueError("bad payload")
    points = rear_cluster_points(doc.get("rear_tracks"), doc.get("bcw_sides"))
  except (TypeError, ValueError, KeyError, AttributeError, OverflowError, RecursionError):
    if smoother is not None:
      smoother.clear()
    return ()
  return smoother.update(points, t) if smoother is not None else points


PARSER_REAR_TRACK_IDS = (2000, 2001)


def parser_rear_cluster_points(points):
  """Cluster points from native opendbc rear-scan parser points.

  The parser (opendbc Hyundai RadarInterface, radartrack) publishes
  BCW-confirmed rear-scan tracks in radarTracks with trackId 2000/2001
  and the existing corner430 source label (no capnp schema change).
  Convert scan-origin XY to calibrated cluster points with the same
  gates as the payload path. Malformed points are skipped.
  """
  out = []
  for point in points or ():
    try:
      if str(point.radarSource) != "corner430" or int(point.trackId) not in PARSER_REAR_TRACK_IDS:
        continue
      if not getattr(point, "measured", False):
        continue
      x, y = float(point.dRel), float(point.yRel)
    except (AttributeError, TypeError, ValueError, OverflowError):
      continue
    side = "L" if point.trackId == 2000 else "R"
    if (math.isfinite(x) and math.isfinite(y) and -25.5 <= x <= 15.0
        and 1.4 <= abs(y) <= 9.0 and (side == "L") == (y > 0)):
      out.append(_cluster_point(point.trackId, x, y))
  return tuple(out)


def nominal_cluster_points(bcw_sides, exclude_track_ids=()):
  """BCW nominal entry points for sides without a real track point.

  Display-only fiction for the OEM cluster gradual entry; never enters
  radarTracks/radard (SideLaneTracker excludes nominal from injection).
  """
  if not isinstance(bcw_sides, dict):
    return ()
  out = []
  for side, track_id in (("L", 2000), ("R", 2001)):
    if bcw_sides.get(side) is True and track_id not in exclude_track_ids:
      out.append(_cluster_point(track_id, BCW_NOMINAL_X_M,
                                BCW_NOMINAL_Y_M if side == "L" else -BCW_NOMINAL_Y_M,
                                nominal=True))
  return tuple(out)


def bcw_flags_from_frame(src, address, dat):
  """(left, right) BCW flags from a 0x1BA frame, else None."""
  if src == 0 and address == 0x1BA and dat is not None and len(dat) == 24:
    return dat[3] >> 6 in (1, 2), dat[4] & 3 in (1, 2)
  return None


def read_snapshot(payload):
  return read_display(payload)[:2]


def read_points(payload):
  return read_snapshot(payload)[0]


def main():
  from openpilot.cereal import messaging
  os.nice(10)
  can = messaging.sub_sock("can", timeout=500)
  pub = messaging.PubMaster([SERVICE])
  radar = RadarInterface()
  while True:
    event = messaging.recv_one(can)
    if event is not None:
      payload = radar.update(event)
      if payload:
        msg = messaging.new_message(None, valid=True, logMonoTime=event.logMonoTime)
        msg.customReservedRawData0 = payload
        pub.send(SERVICE, msg)


if __name__ == "__main__":
  main()
