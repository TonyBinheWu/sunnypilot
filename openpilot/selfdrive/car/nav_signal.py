"""Automatic turn signals for the turns of a route, adapted to this tree's SPAS session.

Pure logic only: no messaging, params, capnp or navigation imports, so it can be unit tested
without native builds. hyundai_spas.SpasSignals owns the CAN/SPAS session and feeds this
controller's desired (source, side, request id) into it with priority
stalk > parked test > web/phone > nav > worker intent.

Behaviour (from the source implementation, adapted):
- Nav: signal on 100 m before a route turn, kept through the turn until the steering wheel
  unwinds below 15 deg (after actually turning) or 8 s pass, at most 300 s. The stalk always
  wins and suppresses the signal for that maneuver. Fork and ramps count, rotary/roundabout
  and u-turn do not (exit side is ambiguous from the instruction alone).
- Lane changes that the route asks for (lane): DesireHelper says so before it starts one and waits until the
  lamp has been lit for a while. It stays on until the change is done. At a fork or an exit the signal
  also comes on earlier the faster the car is.
- Phone: Ev6PhoneSignal JSON {side, id, time}; a press must be repeated (heartbeat), the lamp
  goes off after 3 s of silence, at most 60 s per press. Light only: masked out of carState,
  so it starts no lane change and no turn.
- Our own (nav/phone) lamp is masked out of carState; the driver's stalk side and the hazard
  lights pass through. Web/worker lamps are NOT masked: those are meant to be seen like the
  lever.
- Fail-safe give-up for the rest of the drive: no lamp feedback twice, repeated SPAS session
  failures, or CAN errors while signalling.
- route_go_ahead(): our own nav signal, once actually lit, is the model's go-ahead for that
  turn near the junction (<=30 m, <32 km/h, latActive, no driver blinker). Turn desire only,
  never a lane change; fork/off-ramp do not qualify.
"""
import json
import math

PARAM, TEST_PARAM, STATUS_PARAM = "Ev6NavSignal", "Ev6NavSignalTest", "Ev6NavSignalStatus"
PHONE_PARAM = "Ev6PhoneSignal"  # {"side": "left"|"right"|"", "id": one per press, "time": monotonic s of last repeat}

DISTANCE = 100.0            # m before the turn the signal comes on
# s before a fork or an exit, there the car changes lanes: the exit lane of a motorway begins 200 m and more before it. At most FORK_DISTANCE m
FORK_SLOW, FORK_FAST = (50 / 3.6, 8.0), (80 / 3.6, 12.0)
RAMP_LEAD, FORK_DISTANCE = 6.0, 400.0  # s before the way up, that may have a street before it
PASSED = -30.0              # maneuver distance may go this far past the turn before it counts as passed
NEXT_MANEUVER = 30.0        # m the distance must grow by (same kind/modifier) to count as another maneuver
STRAIGHT, TURNED, UNWIND_TIME = 15.0, 25.0, 8.0  # steering deg / deg / s through the turn
FORK_UNWIND_TIME = 2.5      # s after a fork or an exit, we are over when it is passed
HOLD_TIME = 300.0           # s, a long wait at a light
NO_LAMP_TIME, NO_LAMP_LIMIT = 2.5, 2   # s of active session without light, times until give-up
SESSION_FAIL_LIMIT = 2
NEW_ERRORS = 20             # CAN errors while signalling
MASK_DARK, MASK_TIME = 0.3, 30.0       # s without light until lamps count as the driver's again
PHONE_SILENCE, PHONE_TIME = 3.0, 60.0  # s without a repeat, longest per press
GO_AHEAD_NEAR, GO_AHEAD_SPEED = 30.0, 32.0 / 3.6  # m, m/s
NAV_FRESH = 2.0             # s, navInstruction(Carrot) freshness

# Conservative turn kinds: rotary/roundabout excluded (exit side ambiguous), merge excluded.
TURN_KINDS = frozenset(("turn", "fork", "off ramp", "on ramp", "end of road"))
GO_AHEAD_KINDS = frozenset(("turn", "end of road"))
LANE_KINDS = frozenset(("fork", "off ramp"))  # signalled also without Ev6NavSignal, there the car changes lanes
SIDES = {"left": "left", "sharp left": "left", "slight left": "left",
         "right": "right", "sharp right": "right", "slight right": "right"}
_SKIP_KINDS = frozenset(("depart", "notification", "new name", "continue", "invalid", ""))


def maneuver_side(kind, modifier, kinds=TURN_KINDS):
  """'left'/'right' if this maneuver should be signalled, else None."""
  if not isinstance(kind, str) or not isinstance(modifier, str):
    return None
  return SIDES.get(modifier.strip().lower()) if kind.strip().lower() in kinds else None


def reach(kind, v_ego):
  """m before the maneuver that the signal comes on."""
  if kind not in ("fork", "off ramp", "on ramp") or not isinstance(v_ego, (int, float)) or not math.isfinite(v_ego):
    return DISTANCE
  (slow, short), (fast, long) = FORK_SLOW, FORK_FAST
  lead = RAMP_LEAD if kind == "on ramp" else short + (long - short) * min(max((v_ego - slow) / (fast - slow), 0.0), 1.0)
  return min(FORK_DISTANCE, max(DISTANCE, v_ego * lead + 20.0))


def _maneuver_tuple(distance, kind, modifier):
  try:
    distance = float(distance)
  except (TypeError, ValueError):
    return None
  if not math.isfinite(distance) or not isinstance(kind, str) or not isinstance(modifier, str):
    return None
  return distance, kind.strip().lower(), modifier.strip().lower()


def extract_maneuver(instruction):
  """(distance m, kind, modifier) of the next actionable maneuver, or None.

  Prefers allManeuvers (skipping depart/continue style steps and those that are behind us: the list keeps
  them for kilometres), falls back to the primary maneuverType/maneuverModifier/maneuverDistance fields.
  """
  if instruction is None:
    return None
  for step in getattr(instruction, "allManeuvers", None) or ():
    maneuver = _maneuver_tuple(getattr(step, "distance", None), getattr(step, "type", None),
                               getattr(step, "modifier", None))
    if maneuver is None or maneuver[0] < PASSED:
      continue
    if maneuver[1] in _SKIP_KINDS and maneuver[2] in ("", "straight"):
      continue
    return maneuver
  return _maneuver_tuple(getattr(instruction, "maneuverDistance", None),
                         getattr(instruction, "maneuverType", None),
                         getattr(instruction, "maneuverModifier", None))


def _fresh_instructions(sm, now, max_age):
  for service in ("navInstructionCarrot", "navInstruction"):
    try:
      if service in sm.valid and sm.valid[service] and sm.alive[service] and 0 <= now - sm.recv_time[service] < max_age:
        yield sm[service]
    except Exception:
      continue


def pick_maneuver(sm, now, max_age=NAV_FRESH):
  """Next maneuver from a SubMaster-like object: navInstructionCarrot preferred, native fallback."""
  for instruction in _fresh_instructions(sm, now, max_age):
    try:
      maneuver = extract_maneuver(instruction)
    except Exception:
      continue
    if maneuver is not None:
      return maneuver
  return None


def active_lanes(sm, now, max_age=NAV_FRESH):
  """Whether the route may use each lane before the next maneuver, from the left. Empty when the map does not tell."""
  for instruction in _fresh_instructions(sm, now, max_age):
    if lanes := tuple(bool(lane.active) for lane in getattr(instruction, "lanes", None) or ()):
      return lanes
  return ()


class TurnWish:
  """Which side the route wants signalled now, through the turn."""

  def __init__(self):
    self.side = None
    self.reach = DISTANCE
    self.last = None       # (min distance, kind, modifier) of the current maneuver
    self.done = False      # nothing more for this maneuver (stalk took over / gave up)
    self.unwind = None     # deadline for the wheel to come back after the maneuver changed
    self.turned = False    # steering actually turned since the unwind started

  def finish(self):
    """Driver took over or it does not work here. A stalk press far before the turn says
    nothing about the turn, so only suppress a maneuver already within signalling range."""
    self.side = self.unwind = None
    self.turned = False
    self.done = self.done or (self.last is not None and self.last[0] <= self.reach)

  def _start_unwind(self, now):
    if self.side is not None and self.unwind is None:
      self.unwind, self.turned = now + (FORK_UNWIND_TIME if self.last is not None and self.last[1] in LANE_KINDS else UNWIND_TIME), False

  def update(self, maneuver, steering_deg, now, v_ego=0.0, kinds=TURN_KINDS):
    angle = abs(steering_deg) if isinstance(steering_deg, (int, float)) and math.isfinite(steering_deg) else 0.0
    if maneuver is None:
      # Route lost: through the turn if we were already at the junction, else off.
      if self.side is not None and self.unwind is None:
        if self.last is not None and self.last[0] <= 40.0:
          self._start_unwind(now)
        else:
          self.side = None
    else:
      distance, kind, modifier = maneuver
      if self.last is None or (kind, modifier) != self.last[1:] or distance > self.last[0] + NEXT_MANEUVER:
        self.done = False
        self._start_unwind(now)
        self.last = (distance, kind, modifier)
      else:
        self.last = (min(distance, self.last[0]), kind, modifier)
      # Slowing down for the exit does not switch it off again
      self.reach = max(reach(kind, v_ego), self.reach if self.side is not None and self.unwind is None else 0.0)
      wanted = maneuver_side(kind, modifier, kinds) if PASSED <= distance <= self.reach and not self.done else None
      if self.unwind is not None:
        if wanted == self.side and wanted is not None:
          self.unwind = None  # the next turn follows at once to the same side
      elif self.side is None or wanted is None:
        self.side = wanted
    if self.unwind is not None and self.side is not None:
      self.turned = self.turned or angle > TURNED
      if now > self.unwind or (self.turned and angle < STRAIGHT):
        self.side = self.unwind = None
        self.turned = False
    return self.side


class LampMask:
  """Keeps our own nav/phone signal out of carState; driver stalk side and hazards pass."""

  def __init__(self):
    self.side, self.since, self.dark, self.driver, self.until = None, 0.0, None, None, 0.0

  def ours(self, side, now):
    if side != self.side or self.driver is not None:
      self.side, self.since, self.dark, self.driver = side, now, None, None
    self.since = now  # MASK_TIME counts from the end of our signal, a long one must not turn into the driver's

  def update(self, cs, stalk_side, now):
    if self.driver is not None and now > self.until:
      self.side = self.driver = None
    if self.side is None or (cs.leftBlinker and cs.rightBlinker):
      return  # nothing of ours, or the hazard lights
    if stalk_side in ("left", "right"):
      self.driver, self.until = stalk_side, now + 1.5
    lit = cs.leftBlinker if self.side == "left" else cs.rightBlinker
    if self.driver is not None:
      if self.driver != self.side:
        self._mask(cs)
      return
    self.dark = None if lit else (self.dark if self.dark is not None else now)
    if (self.dark is not None and now - max(self.dark, self.since) > MASK_DARK) or now - self.since > MASK_TIME:
      self.side = None
      return
    self._mask(cs)

  def _mask(self, cs):
    setattr(cs, f"{self.side}Blinker", False)
    code = 1 if self.side == "left" else 2
    if getattr(cs, "blinkerLamp", 0) == code:
      cs.blinkerLamp = self.driver and (1 if self.driver == "left" else 2) or 0


def parse_phone_value(raw):
  """(side, id, time) from the Ev6PhoneSignal param value (dict/str/bytes), or None."""
  try:
    if isinstance(raw, (bytes, bytearray)):
      raw = raw.decode()
    if isinstance(raw, str):
      raw = json.loads(raw) if raw.strip() else None
    if not isinstance(raw, dict):
      return None
    side, press_id, stamp = raw.get("side"), raw.get("id"), raw.get("time")
    if side not in ("left", "right", "") or press_id is None:
      return None
    stamp = float(stamp)
    if not math.isfinite(stamp):
      return None
    return side, press_id, stamp
  except Exception:
    return None


class PhoneSignal:
  """Phone buttons: a press must be repeated; silence or 60 s ends it. Light only."""

  def __init__(self):
    self.value = None      # (side, id, time) last read from the param
    self.seen_id = None
    self.pushed = None
    self.end = 0.0

  def stop(self):
    self.pushed = None

  def update(self, pressed, now, allowed=True):
    """Returns (side or None, new_press_event)."""
    event = False
    if self.value is not None and self.value[1] != self.seen_id:
      side, self.seen_id, stamp = self.value
      if allowed and 0 <= now - stamp < PHONE_SILENCE:
        event = True
        self.pushed, self.end = (side or None), now + PHONE_TIME
    if (pressed or not allowed or self.value is None or now - self.value[2] > PHONE_SILENCE
        or now > self.end):
      self.pushed = None
    return self.pushed, event


class NavSignalController:
  """Decides the nav/phone desired signal; SpasSignals runs the session and reports back."""

  def __init__(self):
    self.enabled = True    # Ev6NavSignal: also at junctions. SpasSignals overwrites it from the param
    self.wish = TurnWish()
    self.phone = PhoneSignal()
    self.mask = LampMask()
    self.lamps = (False, False)          # raw lamp phase (left, right), before masking
    self.flashes = {"left": 0, "right": 0}
    self.desired = (None, None, None)    # source, side, request id
    self.session_source = self.session_side = None
    self.session_state = "idle"
    self.active_since = None
    self.flash_baseline = 0
    self.error_baseline = None
    self.failures = 0
    self.given_up = False
    self.seq = 0
    self._request_key = None
    self._counted_failure_for = None
    self._auto = ["off"]
    self._drive = False
    self._v_ego = 0.0
    self._maneuver = None
    self.maneuver_at = -math.inf         # when a route last told a maneuver
    self.lane_done = False               # the lane change that is asked for now is no longer signalled by us

  # -- lamp feedback -------------------------------------------------------
  def observe_lamps(self, left, right):
    for side, on in (("left", bool(left)), ("right", bool(right))):
      if on and not self.lamps[0 if side == "left" else 1]:
        self.flashes[side] += 1
    self.lamps = (bool(left), bool(right))

  def _lamp_lit(self, side):
    return self.lamps[0] if side == "left" else self.lamps[1]

  # -- session feedback from SpasSignals -----------------------------------
  def note_session(self, state, request, direction, reason, now):
    source = None
    if isinstance(request, str) and direction in ("left", "right"):
      if request.startswith("nav:"):
        source = "nav"
      elif request.startswith("phone:"):
        source = "phone"
    if source is not None and state != "idle":
      self.mask.ours(direction, now)
      if (self.session_source, self.session_side) != (source, direction) and state != "active":
        self.active_since = None
      if state == "active" and self.active_since is None:
        self.active_since = now
        self.flash_baseline = self.flashes[direction]
        self._counted_failure_for = None
      if state in ("restore_enable", "restore_default", "restore_stock", "failed") and \
         reason not in ("", "request_ended", "driver_override", "near_object") and self._counted_failure_for != request:
        self._counted_failure_for = request
        self.failures += 1
        self.given_up = self.given_up or self.failures >= SESSION_FAIL_LIMIT
        if source == "nav":
          self._finish_nav()
        else:
          self.phone.stop()
    if state == "idle" or source is None:
      if state == "idle":
        self.session_source = self.session_side = None
        self.active_since = None
        self.error_baseline = None
    else:
      self.session_source, self.session_side = source, direction
    self.session_state = state

  # -- main decision ---------------------------------------------------------
  def update(self, now, *, maneuver=None, steering_deg=0.0, gear="drive", lat_active=False,
             op_enabled=False, can_valid=True, stalk_side=None, stalk_pressed=False,
             stalk_fresh=True, can_errors=None, lane=None, v_ego=0.0):
    """Returns (source, side, request_id) desired now, or (None, None, None)."""
    self._maneuver = maneuver
    if maneuver is not None:
      self.maneuver_at = now
    if lane not in ("left", "right"):
      lane, self.lane_done = None, False
    self._v_ego = v_ego
    self._drive = gear == "drive" and (lat_active or op_enabled)
    phone_allowed = can_valid and not self.given_up and gear in ("drive", "park", "neutral")
    phone_side, phone_event = self.phone.update(stalk_pressed, now, allowed=phone_allowed)
    if phone_event:
      self._finish_nav()  # a phone press also ends the route signal for this maneuver

    nav_side = None
    nav_on = self._drive and can_valid and not self.given_up
    if stalk_pressed:
      self._finish_nav()
      self.phone.stop()
      phone_side = None
    elif nav_on:
      nav_side = self.wish.update(maneuver, steering_deg, now, v_ego, TURN_KINDS if self.enabled else LANE_KINDS)
      if lane is not None and not self.lane_done:
        nav_side = lane  # what the car is about to do goes before what comes later
    elif self.wish.side is not None:
      self.wish.side = self.wish.unwind = None  # not driving: off at once, may return

    # Fail-safes while our session is actually sending.
    if self.session_source is not None and self.active_since is not None and self.session_state == "active":
      side = self.session_side
      opposite = self._lamp_lit("right" if side == "left" else "left")
      hazards = all(self.lamps)
      if hazards or opposite or not stalk_fresh or not can_valid:
        self._stop_ours()
        nav_side = phone_side = None
      elif can_errors is not None and self.error_baseline is not None and \
          (can_errors[1] > self.error_baseline[1] or can_errors[0] > self.error_baseline[0] + NEW_ERRORS):
        self.given_up = True
        self._stop_ours()
        nav_side = phone_side = None
      elif now - self.active_since > HOLD_TIME:
        self._stop_ours()
        nav_side = phone_side = None
      elif now - self.active_since > NO_LAMP_TIME and self.flashes[side] == self.flash_baseline \
          and not self._lamp_lit(side):
        self.failures += 1
        self.given_up = self.given_up or self.failures >= NO_LAMP_LIMIT
        self._stop_ours()
        nav_side = phone_side = None
    if can_errors is not None and self.session_state == "active" and self.error_baseline is None:
      self.error_baseline = can_errors

    if phone_side is not None:
      source, side = "phone", phone_side
    elif nav_side is not None:
      source, side = "nav", nav_side
    else:
      source = side = None
    key = (source, side, self.phone.seen_id if source == "phone" else None,
           self.wish.last[1:] if source == "nav" and self.wish.last and self.wish.side == side else None)
    if source is None:
      self._request_key = None
      self.desired = (None, None, None)
    else:
      last = self._request_key
      if key != last:
        # From the lane change to the exit itself and back the lamp just stays on
        if last is None or key[:3] != last[:3] or source != "nav" or None not in (key[3], last[3]):
          self.seq += 1
        self._request_key = key
      request = f"phone:{str(self.phone.seen_id)[:40]}" if source == "phone" else f"nav:{self.seq}"
      self.desired = (source, side, request)
    self._update_auto(now, stalk_fresh)
    return self.desired

  def _finish_nav(self):
    self.wish.finish()
    self.lane_done = True

  def owns_route(self, now):
    """True while the signals of the route are ours, then the worker must not signal the same again."""
    return not self.given_up and (self.desired[0] == "nav" or 0 <= now - self.maneuver_at < 5.0)

  def _stop_ours(self):
    if self.session_source == "nav":
      self._finish_nav()
    elif self.session_source == "phone":
      self.phone.stop()
    else:
      self._finish_nav()
      self.phone.stop()

  def showing(self):
    """Side we signal for the route once the lamp is actually lit, else '' (customReservedRawData1)."""
    if self.session_source == "nav" and self.session_state == "active" and self.session_side:
      if self.flashes[self.session_side] > self.flash_baseline or self._lamp_lit(self.session_side):
        return self.session_side
    return ""

  def driver_side(self):
    left, right = self.lamps
    if left and right:
      return "both"
    if self.session_source is not None or (self.mask.side is not None and self.mask.driver is None):
      return ""
    return "left" if left else "right" if right else ""

  def _update_auto(self, now, stalk_fresh):
    if not self.enabled:
      self._auto = ["off"]
    elif self.given_up:
      self._auto = ["failed"]
    elif not self._drive:
      self._auto = ["op"]
    elif not stalk_fresh:
      self._auto = ["bus"]
    elif self._maneuver is None:
      self._auto = ["route"]
    else:
      distance, kind, modifier = self._maneuver
      side = maneuver_side(kind, modifier)
      if side is None or distance < PASSED:
        self._auto = ["none"]
      elif self.wish.done:
        self._auto = ["done"]
      else:
        self._auto = ["wait", side, max(round(distance - reach(kind, self._v_ego)), 0)]

  def status_dict(self):
    """Who signals which side, or why nobody does (customReservedRawData2)."""
    on = self.session_side if self.session_source is not None and self.session_state != "idle" else ""
    return {"on": on or "", "by": self.session_source or "", "driver": self.driver_side(),
            "auto": list(self._auto), "lamps": [int(x) for x in self.lamps]}


def route_go_ahead(lit, lit_age, maneuver, v_ego, lat_active, driver_blinker, prev_side):
  """Latched turn side our own lit nav signal authorizes at the junction, or None.

  Latches only within GO_AHEAD_NEAR of a turn/end-of-road maneuver to the lit side, below
  32 km/h, latActive, no driver blinker; then stays until the lit signal goes off/changes,
  speed rises, lateral drops, or the driver uses the stalk. Never a lane change.
  """
  try:
    if lit not in ("left", "right") or lit_age is None or not 0 <= lit_age < 0.5:
      return None
    if not lat_active or driver_blinker or not isinstance(v_ego, (int, float)) \
        or not math.isfinite(v_ego) or v_ego >= GO_AHEAD_SPEED:
      return None
    if prev_side == lit:
      return lit
    if maneuver is None:
      return None
    distance, kind, modifier = maneuver
    if distance <= GO_AHEAD_NEAR and maneuver_side(kind, modifier, GO_AHEAD_KINDS) == lit:
      return lit
  except Exception:
    return None
  return None
