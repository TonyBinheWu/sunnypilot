"""Comma SPAS transport for the existing physical-indicator intent policy."""
import math

from openpilot.selfdrive.car.drive_indicator import DriveIndicator
from openpilot.selfdrive.car.nav_signal import (NavSignalController, PARAM as NAV_PARAM, PHONE_PARAM,
                                                STATUS_PARAM as NAV_STATUS_PARAM, TEST_PARAM as NAV_TEST_PARAM,
                                                parse_phone_value, pick_maneuver)
from openpilot.selfdrive.car.parked_indicator import ParkedIndicator, DURATION, FLASH_COUNT

from opendbc.car.hyundai.spas import Session, PiggybackSession, PatchSequence, frame, SPAS
from opendbc.car.hyundai.values import HyundaiFlags, HyundaiSafetyFlags
from opendbc.car.hyundai.stalk_trial import replay
from opendbc.car.hyundai.hyundaicanfd import CanBus, create_spas_messages
from opendbc.can import CANPacker
from types import SimpleNamespace
from tools.jetlink.blink_protocol import Process, fresh  # noqa: TID251 -- shared standalone indicator worker


class SpasSignals:
  def __init__(self, cp, params):
    self.enabled = cp.brand == 'hyundai' and bool(cp.flags & HyundaiFlags.CANFD_SPAS_BLINKERS) and not cp.passive
    self.kick = self.enabled and bool(cp.flags & HyundaiFlags.CANFD_BLINKER_KICK)
    self.kick_disabled = False
    piggyback = self.kick and any(c.safetyParam & HyundaiSafetyFlags.CANFD_SPAS_PIGGYBACK for c in getattr(cp, 'safetyConfigs', ()))
    self.kick_mode = 1 if piggyback else 0  # as the Panda was set up at the start of this drive
    self.params = params
    self.session = (PiggybackSession if piggyback else Session)(CanBus(cp).ECAN, ev6=cp.carFingerprint == 'KIA_EV6') if self.enabled else None
    self.worker = None
    self.feedback_at = self.settings_at = 0.
    self.worker_retry = 0.
    self.web_indicator = ParkedIndicator()
    self.web_feedback_stamp = None
    self.web_flashes = 0
    self.web_lit = False
    self.web_active = False
    self.drive = None        # DriveIndicator while a press of the web button while driving is running
    self.drive_report = None
    self.until_changed = self.auto_allowed = False
    self.test_setting = 0
    self.test_request = None
    self.test_until = 0.
    self.test_direction = None
    self.test_pulse = False
    self.test_direct = False
    self.test_hold = False
    self.direct_next = self.direct_started = 0.
    self.direct_cooldown = 0.
    self.direct_counter = {}
    self.phase_sent = {}
    self.phase_until = 0.
    self.phase_confirmed = False
    self.stock_received = {}
    self.patch = None
    self.controller_frame = 0
    self.last_update = None
    self.test_blocked = ()
    self.test_can_health = None
    self.test_serial = 0
    self.stalks = None
    self.driver_override = False
    self.hold_value = 1
    self.hold_supported = cp.carFingerprint == 'HYUNDAI_IONIQ_5_PE'
    self.pulse_started = None
    self.lamp_confirmed = False
    self.intent = None
    self.driver_data = None
    self.trial_stalk = None
    self.driver_at = -math.inf
    self.driver_counter = -1
    self.driver_count = 0
    self.driver_active = False
    self.status = 'disabled' if not self.enabled else 'waiting_stock'
    # Adapted nav/phone turn signals (nav_signal.py). Only fed to the session when the
    # CanfdBlinkerKick path is enabled; web/worker lamps stay unmasked, nav/phone are masked.
    self.nav = NavSignalController()
    self.nav_failed = False
    self.merge = None  # side to signal from an acceleration lane
    self.nav_test_pending = None
    self.nav_test_stamp = None
    self.nav_test_side = None
    self.nav_status_text = None

  @staticmethod
  def can_health(pandas):
    counts = []
    if not pandas:
      return None
    for panda in pandas:
      # These indices are physical controllers, not CanData logical buses.
      # Watch all controllers rather than guessing the harness orientation.
      for i in range(3):
        health = getattr(panda, f'canState{i}', None)
        if health is None or any(getattr(health, key, True) for key in ('busOff', 'errorWarning', 'errorPassive')):
          return None
        for key in ('totalErrorCnt', 'busOffCnt', 'totalTxLostCnt', 'totalRxLostCnt'):
          value = getattr(health, key, None)
          if not isinstance(value, int) or value < 0:
            return None
          counts.append(value)
    return tuple(counts)

  def observe(self, can_list, now):
    if self.enabled:
      for stamp, packets in can_list:
        for address, data, bus in packets:
          self.session.observe(address, bus, data, now)
          if address in SPAS and bus == self.session.bus:
            received = stamp / 1e9
            if 0 <= now-received < .1:
              self.stock_received[address] = received
          if address == 0x3C1 and bus == self.session.bus:
            crc = 0
            for byte in data[1:]:
              crc ^= byte
              for _ in range(8):
                crc = ((crc << 1) ^ (0x1d if crc & 0x80 else 0)) & 255
            if len(data) == 8 and data[0] == crc ^ 0x65:
              count = data[1] >> 4
              # The event counter stays constant while idle. Repeated valid
              # 5 Hz CAN reception is fresh; this is not a SPAS cycle counter.
              continuous = 0 <= now-self.driver_at < .5
              self.driver_count = min(10, self.driver_count+1) if continuous else 1
              self.driver_data = bytes(data)
              self.driver_at, self.driver_counter = now, count
              self.driver_active = bool(data[3] & 0x40 or data[4] & 0x51)
              self.driver_override |= self.driver_active
            else:
              self.driver_count = 0

  def stalk_side(self, now):
    """Driver stalk side from the raw 0x3C1 frame, '' neutral, None unknown/stale."""
    if self.driver_data is None or not 0 <= now-self.driver_at < .5 or len(self.driver_data) != 8:
      return None
    left, right = bool(self.driver_data[3] & 0x40), bool(self.driver_data[4] & 0x01)
    return 'left' if left and not right else 'right' if right and not left else ''

  def mask_car_state(self, cs, now):
    """Snapshot raw lamps, then keep our own nav/phone lamp out of carState before publish."""
    if not self.enabled:
      return
    try:
      if getattr(cs, 'turnLampPhaseValid', False):
        phase = str(cs.turnLampState)
        self.nav.observe_lamps(phase in ('left', 'both'), phase in ('right', 'both'))
      else:
        self.nav.observe_lamps(cs.leftBlinker, cs.rightBlinker)
      if self.drive is not None and self.drive.auto:
        if self.drive.quiet(now):
          self.nav.mask.ours(self.drive.side, now)
        elif self.nav.mask.side == self.drive.side and self.nav.mask.driver is None:
          self.nav.mask.side = None  # from now on it is seen like the lever
      self.nav.mask.update(cs, self.stalk_side(now) or None, now)
    except Exception:
      self.nav_failed = True

  def _nav_status(self, text):
    if text != self.nav_status_text:
      self.nav_status_text = text
      try:
        self.params.put(NAV_STATUS_PARAM, text)
      except Exception:
        pass

  def _read_nav_params(self):
    """Ev6NavSignal (default off) / Ev6PhoneSignal / Ev6NavSignalTest, kick path only."""
    try:
      self.nav.enabled = bool(self.params.get_bool(NAV_PARAM))
      self.nav.phone.value = parse_phone_value(self.params.get(PHONE_PARAM))
      test = self.params.get_int(NAV_TEST_PARAM)
    except Exception:
      self.nav_failed = True  # e.g. staged update with the previous param registry: fail safe off
      return
    if test:
      try:
        self.params.put_int(NAV_TEST_PARAM, 0)
      except Exception:
        try:
          self.params.remove(NAV_TEST_PARAM)
        except Exception:
          pass
      if test in (1, 2):
        self.nav_test_pending = 'left' if test == 1 else 'right'
      else:
        self._nav_status(f'invalid test {test}: use 1 left, 2 right')

  @staticmethod
  def route_lane(sm, now):
    """Side of the lane change that the route asks for and that is about to start or under way, else None."""
    if 'modelV2' not in sm.valid or not sm.valid['modelV2'] or not sm.alive['modelV2'] or not 0 <= now-sm.recv_time['modelV2'] < .35:
      return None
    meta = sm['modelV2'].meta
    side = str(meta.autoTurnSignal) if meta.autoTurnSignalLaneChange else ''
    return side if side in ('left', 'right') else None

  @staticmethod
  def _can_errors(sm):
    try:
      states = [getattr(p, f'canState{i}') for p in sm['pandaStates'] for i in range(3)] \
        if 'pandaStates' in sm.valid and sm.valid['pandaStates'] else []
      return (sum(s.totalErrorCnt for s in states), sum(s.busOffCnt for s in states)) if states else None
    except Exception:
      return None

  def finish_web_test(self, cs, now, guard_valid):
    if self.web_feedback_stamp is None:
      return
    reason = self.session.reason
    complete = self.web_flashes == FLASH_COUNT
    if reason in ('', 'request_ended'):
      if not complete:
        if now < self.test_until and not reason:
          return
        reason = 'lamp_feedback_missing'
      elif not guard_valid or not getattr(cs, 'turnLampPhaseValid', False) or str(cs.turnLampState) != 'dark':
        reason = 'lamp_feedback_missing'
      elif now >= self.web_feedback_stamp + DURATION or self.session.state == 'failed':
        reason = 'restore_unconfirmed'
      elif (self.session.state == 'idle' and self.session.restore_ack and self.session.stock_resumed
            and self.session.stock_ready(now) and self.session.stock_direction == 0 and now - self.test_until >= 1.):
        reason = None
      else:
        # Wait through a full EV6 blink period with the lamp dark, and for fresh OEM traffic.
        return
    confirmed = complete and not reason
    if self.web_feedback_stamp == self.nav_test_stamp:
      self._nav_status(f"{self.nav_test_side}: {'done' if confirmed else reason or 'lamp_feedback_missing'}")
      self.nav_test_stamp = self.nav_test_side = None
    self.web_indicator.finish(self.web_feedback_stamp, confirmed, reason, flashes=self.web_flashes, stock_restored=confirmed)
    self.web_feedback_stamp = None

  def end_drive(self, reason):
    if self.drive is not None:
      self.web_indicator.progress(self.drive.report, reason)
      self.drive = self.drive_report = None

  def start_drive(self, tap, cs, now, healthy, continuous, *, auto=False):
    """Returns why a press while driving is refused. The Panda checks the lever, the stock messages and the handover itself."""
    # A web press outranks our own nav/phone signal: it may preempt that session (the
    # session restores stock first, then the web request is fed; see the preempt shim).
    preempting = self.nav.session_source is not None and self.session.state != 'idle' and not auto
    checks = (
      (str(cs.gearShifter) == 'drive', 'not_in_drive'),
      (cs.canValid, 'controller_or_can_not_ready'),
      (self.driver_count >= 3 and 0 <= now-self.driver_at < .5, 'stalk_data_not_ready'),
      (not self.driver_override, 'driver_override'),
      ((self.session.state == 'idle' or preempting) and self.web_feedback_stamp is None, 'spas_session_busy'),
      (self.session.stock_ready(now) or preempting, 'stock_spas_not_ready'),
      (self.session.stock_available(now) or preempting, 'stock_conflict'),
      (self.session.stock_direction == 0 and not (cs.leftBlinker or cs.rightBlinker)
       and (preempting or self.nav.mask.side is None), 'indicator_active'),
      ((getattr(cs, 'turnLampPhaseValid', False) and str(cs.turnLampState) == 'dark') or preempting, 'lamp_feedback_missing'),
      (healthy and continuous, 'control_state_not_ready'),
    )
    reason = next((code for passed, code in checks if not passed), None)
    if reason is None:
      self.drive = DriveIndicator(tap[0], tap[1], now, until_changed=self.until_changed, auto=auto)
    return reason

  def drive_ends(self, cs, sm, now, healthy, continuous):
    if self.driver_override:
      return 'driver_override'
    if not healthy or not continuous or str(cs.gearShifter) != 'drive':
      return 'control_state_not_ready'
    if self.session.request == self.drive.request and self.session.reason:
      return self.session.reason
    lane = line = None
    if 'modelV2' in sm.valid and sm.valid['modelV2'] and sm.alive['modelV2'] and 0 <= now-sm.recv_time['modelV2'] < .35:
      meta = sm['modelV2'].meta
      lane = str(meta.laneChangeState), str(meta.laneChangeDirection)
      lines = getattr(sm['modelV2'], 'laneLines', ())
      if len(lines) == 4 and len(near := lines[1 if self.drive.side == 'left' else 2].y):
        line = float(near[0])
    lamp = str(cs.turnLampState) if getattr(cs, 'turnLampPhaseValid', False) else 'unknown'
    if self.nav.session_source is not None and self.session.request != self.drive.request:
      lamp = 'dark'  # still our nav/phone lamp while that session restores, not the driver's
    if self.drive.auto and not self.auto_allowed and not self.drive.changing:
      return 'pressed_again'  # switched off meanwhile
    if self.drive.auto and not self.drive.changing and (cs.brakePressed or cs.gasPressed or cs.steeringPressed):
      return 'driver_override'  # somebody does something else
    return self.drive.update(now, lamp, lane, steering=bool(sm['carControl'].latActive), line=line)

  def update(self, cs, sm, now, initialized, controller_frame=None):
    if not self.enabled:
      return []
    if controller_frame is None:
      controller_frame = self.controller_frame
    self.controller_frame = controller_frame+1
    continuous = self.last_update is not None and 0 <= now-self.last_update < .2
    self.last_update = now
    if self.kick and now >= self.settings_at and not self.kick_disabled:
      self.kick_disabled = not self.params.get_bool('CanfdBlinkerKick') or self.params.get_int('CanfdBlinkerKickMode') != self.kick_mode
    if self.kick_disabled:
      if self.worker is not None:
        self.worker.close(wait=False)
        self.worker = None
      self.intent = None
      if self.web_feedback_stamp is not None:
        self.web_indicator.finish(self.web_feedback_stamp, False, 'kick_disabled', flashes=self.web_flashes)
        self.web_feedback_stamp = None
      self.end_drive('kick_disabled')
      self.status = 'kick_disabled'
      self.nav.enabled = False
      self.nav.phone.stop()
      sends = self.session.update(now, healthy=False)
      try:
        self.nav.note_session(self.session.state, self.session.request, self.session.direction, self.session.reason, now)
      except Exception:
        self.nav_failed = True
      return sends
    if self.worker is None and initialized and now >= self.worker_retry:
      try:
        self.worker = Process('blink_source.py', 'spas')
      except OSError:
        self.worker_retry = now+5.
    healthy = (initialized and cs.canValid and math.isfinite(cs.vEgo) and
               self.driver_count >= 3 and 0 <= now-self.driver_at < .5 and
               str(cs.gearShifter) in ('park', 'neutral', 'drive') and
               all(sm.valid[k] and sm.alive[k] and 0 <= now-sm.recv_time[k] < .35 for k in ('carControl', 'selfdriveState')))
    if self.kick and self.session.state == 'idle' and not self.web_active:
      healthy = healthy and self.session.stock_direction == 0 and not (cs.leftBlinker or cs.rightBlinker)
    stalks = (cs.leftBlinkerStalkCount, cs.rightBlinkerStalkCount)
    stalk_pressed = bool(cs.blinkerLever or (self.stalks is not None and stalks != self.stalks))
    override = bool(stalk_pressed or (cs.leftBlinker and cs.rightBlinker))
    self.stalks = stalks
    if override:
      self.driver_override = True
    if self.session.state == 'idle' and not override and not self.driver_active and self.driver_count >= 3:
      self.driver_override = False
    if now >= self.settings_at:
      setting = 0 if self.kick else self.params.get_int('CanfdBlinkerTest')
      tap = self.web_indicator.take(now)
      synthetic = False
      auto = tap is not None and self.web_indicator.auto
      self.until_changed = self.params.get_bool('SignalUntilChanged')
      self.auto_allowed = self.params.get_bool('AutoLaneChange') or self.params.get_bool('NavLaneChange')
      if auto and (self.drive is not None or not self.auto_allowed or str(cs.gearShifter) != 'drive'):
        self.web_indicator.reply(tap[0], False, 'not_possible', mode='drive')  # it never ends or replaces what somebody pressed
        tap = None
      self.merge = self.web_indicator.merging(now) if self.kick else None
      if self.kick and not self.nav_failed:
        self._read_nav_params()
        if self.nav_test_pending is not None:
          side, self.nav_test_pending = self.nav_test_pending, None
          if tap is not None or self.drive is not None:
            self._nav_status(f'{side}: not started, busy')
          elif self.nav.phone.pushed is not None or self.nav.session_source == 'phone':
            self.nav.phone.stop()
            self._nav_status(f'{side}: phone stopped, set the test again')
          else:
            # Reuse the parked web-button path (all its guards, 7 flashes) for the P test.
            tap, synthetic = (now, side), True
            self.nav_test_stamp, self.nav_test_side = now, side
      if tap is not None and self.drive is not None and not synthetic:
        # Any press while it flashes turns it off
        self.end_drive('pressed_again')
        self.web_indicator.reply(tap[0], True, mode='off')
        tap = None
      elif tap is not None and not synthetic and str(cs.gearShifter) != 'park' and setting == self.test_setting == 0 and self.test_request is None:
        reason = self.start_drive(tap, cs, now, healthy, continuous, auto=auto)
        if reason is None:
          self.nav.wish.finish()  # web outranks nav/phone for this maneuver
          self.nav.phone.stop()
        self.web_indicator.reply(tap[0], reason is None, reason, gear=str(cs.gearShifter), mode='drive')
        tap = None
      web_request = tap is not None and setting == self.test_setting == 0 and self.test_request is None
      accepted = False
      reason = None
      if tap is not None and not web_request:
        if setting:
          reason = 'another_test_selected'
        elif self.test_request is not None:
          reason = 'parked_test_in_progress'
        else:
          reason = 'test_selection_reset'
      if web_request or (setting != self.test_setting and setting in range(1, 19)):
        # Consume the edge even when the parked guard fails; never run later.
        cc, ss = sm['carControl'], sm['selfdriveState']
        parked = (healthy and str(cs.gearShifter) == 'park' and cs.standstill and abs(cs.vEgo) < .01 and
                  not (cc.latActive or cc.longActive or ss.active or ss.enabled) and
                  sm.valid['pandaStates'] and sm.alive['pandaStates'] and 0 <= now-sm.recv_time['pandaStates'] < .75 and
                  len(sm['pandaStates']) > 0 and not any(p.controlsAllowed for p in sm['pandaStates']))
        direct = setting >= 5
        direct_ready = (not direct or (now >= self.direct_cooldown and self.can_health(sm['pandaStates']) is not None and self.session.stock_available(now) and
                        self.session.stock_direction == 0 and not (cs.leftBlinker or cs.rightBlinker)))
        accepted = (parked and (setting <= 2 or self.hold_supported) and self.session.state == 'idle'
                    and self.web_feedback_stamp is None and direct_ready)
        if web_request:
          checks = (
            (str(cs.gearShifter) == 'park', 'not_in_park'),
            (cs.standstill and abs(cs.vEgo) < .01, 'standstill_unconfirmed'),
            (not (cc.latActive or cc.longActive or ss.active or ss.enabled), 'assistance_active'),
            (initialized and cs.canValid, 'controller_or_can_not_ready'),
            (self.driver_count >= 3 and 0 <= now-self.driver_at < .5, 'stalk_data_not_ready'),
            (healthy, 'control_state_not_ready'),
            (parked, 'panda_not_ready_or_controls_allowed'),
            (self.session.state == 'idle', 'spas_session_busy'),
            (continuous, 'control_loop_not_continuous'),
            (not self.driver_override, 'driver_override'),
            (self.session.stock_ready(now), 'stock_spas_not_ready'),
            (self.session.stock_available(now), 'stock_conflict'),
            (self.session.stock_direction == 0 and not (cs.leftBlinker or cs.rightBlinker)
             and self.nav.mask.side is None, 'indicator_active'),
            (getattr(cs, 'turnLampPhaseValid', False) and str(cs.turnLampState) == 'dark', 'lamp_feedback_missing'),
            (now >= self.direct_cooldown, 'test_cooldown'),
          )
          reason = next((code for passed, code in checks if not passed), None)
          accepted = accepted and reason is None
        if accepted:
          self.nav.phone.stop()  # parked test outranks phone; no relight after the test
          self.web_active = web_request
          self.test_serial += 1
          self.test_request = f'park:{self.test_serial}'
          # Pulse/hold and SPAS-only comparisons have independent bounded modes.
          self.test_until = now+(10. if setting in (7, 8, 11, 12, 13, 14, 15, 16, 17, 18) else 3.)
          self.trial_stalk = self.driver_data if setting in (17, 18) else None
          self.test_direction = 'left' if setting % 2 else 'right'
          if web_request:
            self.test_until, self.test_direction = tap[0] + DURATION, tap[1]
            self.web_feedback_stamp = tap[0]
            self.web_flashes, self.web_lit = 0, False
          self.test_pulse = setting in (3, 4, 7, 8, 9, 10, 11, 12)
          self.test_direct = direct
          self.test_hold = setting in (3, 4, 7, 8, 11, 12)
          self.test_blocked = tuple(getattr(p, 'safetyTxBlocked', 0) for p in sm['pandaStates'])
          if setting in (15, 16) and self.patch is None:
            packer = CANPacker('hyundai_canfd_generated')
            bus = SimpleNamespace(ECAN=self.session.bus)
            self.patch = PatchSequence(self.session.bus, lambda tick, direction: create_spas_messages(
              packer, bus, tick, direction == 'left', direction == 'right'))
          if direct:
            self.test_can_health = self.can_health(sm['pandaStates'])
            self.direct_started = self.direct_next = now
            self.phase_sent.clear()
            self.phase_until = now+.5
            self.phase_confirmed = False
            self.direct_cooldown = now+30.
            self.direct_counter = {a: (s.counter+1) % 256 for a, s in self.session.stock.items()}
          self.pulse_started = None
          self.lamp_confirmed = False
      if tap is not None:
        self.web_indicator.reply(tap[0], bool(web_request and accepted), reason, setting=setting, gear=str(cs.gearShifter))
        if synthetic:
          self._nav_status(f"{tap[1]}: {'test started' if web_request and accepted else 'not started, ' + str(reason or 'rejected')}")
          if not (web_request and accepted):
            self.nav_test_stamp = self.nav_test_side = None
      self.test_setting = setting
      self.settings_at = now+.1
    record = self.worker.latest() if self.worker is not None else None
    if record is not None:
      self.intent = record
    record = self.intent or {}
    hold = record.get('hold')
    request = direction = None
    if fresh(record.get('stamp'), now, .2) and record.get('ok') is True:
      if isinstance(hold, dict) and hold.get('direction') in ('left', 'right'):
        request, direction = hold.get('id'), hold['direction']
      else:
        taps = record.get('events', [])
        taps = [e for e in taps if isinstance(e, dict) and fresh(e.get('time'), now, .4)]
        if taps:
          request, direction = taps[-1].get('id'), taps[-1].get('direction')
      if record.get('indicator_origin') in ('lane', 'turn') and self.kick and not self.nav_failed and self.nav.owns_route(now):
        request = direction = None  # the route is signalled right here, a second one would light up again after it
    source = 'worker' if request else None
    if self.kick and not self.nav_failed:
      try:
        cc = sm['carControl']
        stalk = self.stalk_side(now)
        nav_source, nav_side, nav_request = self.nav.update(
          now, maneuver=pick_maneuver(sm, now), steering_deg=getattr(cs, 'steeringAngleDeg', 0.),
          gear=str(cs.gearShifter), lat_active=bool(cc.latActive), op_enabled=bool(cc.enabled),
          can_valid=bool(cs.canValid), stalk_side=stalk or None,
          stalk_pressed=stalk_pressed or bool(stalk), stalk_fresh=stalk is not None,
          can_errors=self._can_errors(sm), lane=self.route_lane(sm, now) or self.merge, v_ego=cs.vEgo)
        if self.drive is not None or self.test_request is not None:
          self.nav.phone.stop()  # web/test outrank phone; a press during them does not queue
          if nav_source == 'phone':
            nav_source = nav_side = nav_request = None
        if self.session.state == 'failed':
          self.nav.given_up = True
          nav_source = nav_side = nav_request = None
        if nav_source is not None:
          source, direction, request = nav_source, nav_side, nav_request  # nav/phone outrank worker
      except Exception:
        self.nav_failed = True
    if self.drive is not None:
      reason = self.drive_ends(cs, sm, now, healthy, continuous)
      if reason is None:
        source, request, direction = 'web', self.drive.request, self.drive.side
        if self.drive.report != self.drive_report:
          self.drive_report = self.drive.report
          self.web_indicator.progress(self.drive_report)
      else:
        self.end_drive(reason)
        source = request = direction = None
    web_guard_valid = False
    if self.test_request is not None:
      cc, ss = sm['carControl'], sm['selfdriveState']
      healthy = (healthy and str(cs.gearShifter) == 'park' and cs.standstill and abs(cs.vEgo) < .01 and
                 not (cc.latActive or cc.longActive or ss.active or ss.enabled) and
                 sm.valid['pandaStates'] and sm.alive['pandaStates'] and 0 <= now-sm.recv_time['pandaStates'] < .75 and
                 len(sm['pandaStates']) > 0 and not any(p.controlsAllowed for p in sm['pandaStates']))
      web_guard_valid = (healthy and continuous and not self.driver_override and not self.test_setting and
                         self.test_blocked == tuple(getattr(p, 'safetyTxBlocked', 0) for p in sm['pandaStates']))
      if self.web_active and not web_guard_valid:
        self.test_until = now
      if self.web_feedback_stamp is not None and now < self.test_until:
        lamp = str(getattr(cs, 'turnLampState', 'unknown'))
        if not getattr(cs, 'turnLampPhaseValid', False) or lamp not in ('dark', self.test_direction):
          self.test_until = now
        elif self.session.state == 'active':
          if self.web_lit and lamp == 'dark':
            self.web_flashes += 1
            if self.web_flashes == FLASH_COUNT:
              self.test_until = now
          self.web_lit = lamp == self.test_direction
      if now < self.test_until and (self.web_active or self.test_setting != 0):
        source, request, direction = 'test', self.test_request, self.test_direction
      else:
        source = request = direction = None
    if self.test_setting in (17, 18) or self.trial_stalk is not None:
      allowed = (self.test_setting in (17, 18) and self.test_request is not None and request == self.test_request and
                 healthy and continuous and not self.driver_override and self.trial_stalk is not None and
                 self.driver_data == self.trial_stalk and self.test_can_health is not None and
                 self.can_health(sm['pandaStates']) == self.test_can_health and
                 self.test_blocked == tuple(getattr(p, 'safetyTxBlocked', 0) for p in sm['pandaStates']))
      self.hold_value = 1
      self.status = 'stalk_trial' if allowed else 'stalk_trial_ended'
      if not allowed:
        self.test_until = min(self.test_until, now)
        self.test_request = None
        self.trial_stalk = None
      elif now >= self.direct_next:
        self.direct_next = now+.05
        return [replay(self.trial_stalk, direction, self.session.bus)]
      return []
    if self.patch is not None and (self.patch.state or self.test_setting in (15, 16)):
      allowed = (self.test_setting in (15, 16) and self.test_request is not None and request == self.test_request and
                 healthy and continuous and not self.driver_override and
                 self.test_can_health is not None and self.can_health(sm['pandaStates']) == self.test_can_health and
                 self.test_blocked == tuple(getattr(p, 'safetyTxBlocked', 0) for p in sm['pandaStates']))
      sends = self.patch.step(controller_frame, allowed, direction)
      self.hold_value = 1
      self.status = 'patch_sequence' if allowed else 'patch_sequence_ended'
      if not allowed:
        self.test_until = min(self.test_until, now)
        self.test_request = None
      return sends
    direct = self.test_request is not None and self.test_direct
    # A selected parked direct test never falls through to automatic/UDS intent.
    parked_selected = direct or self.test_setting >= 5 or now < self.direct_cooldown
    feed_request, feed_direction = (None, None) if parked_selected else (request, direction)
    if source in ('nav', 'phone') and self.session.state == 'idle':
      # Only present the request when the session can actually start it: presenting it
      # while a gate fails would consume the session's changed-request edge.
      stalk = self.stalk_side(now)
      if not (healthy and continuous and not self.driver_override and stalk == ''
              and not any(self.nav.lamps) and self.nav.mask.side is None
              and self.session.stock_available(now) and self.session.stock_direction == 0):
        feed_request = feed_direction = None
    if source in ('nav', 'phone', 'web') and self.session.state not in ('idle', 'failed') \
        and (feed_request != self.session.request or feed_direction != self.session.direction):
      # Preempt a lower-priority session: feed nothing until it has restored stock and is
      # idle, then the desired request starts on a fresh changed-request edge.
      feed_request = feed_direction = None
      if self.drive is not None:
        self.drive.started = now  # lamp-feedback timers start once the web request is fed
    duration = (DURATION if self.web_active else self.drive.longest if self.drive is not None else
                3. if self.test_request is not None else 60. if source == 'phone' else 300.)
    sends = self.session.update(now, healthy=healthy, request=feed_request,
                                direction=feed_direction, duration=duration,
                                driver_override=self.driver_override)
    if self.kick and not self.nav_failed:
      try:
        self.nav.note_session(self.session.state, self.session.request, self.session.direction,
                              self.session.reason, now)
      except Exception:
        self.nav_failed = True
    if self.drive is not None and self.session.state == 'active' and self.session.request != self.drive.request:
      self.end_drive('spas_session_busy')
    if self.web_active:
      self.finish_web_test(cs, now, web_guard_valid)
    self.hold_value = 1  # suppress the old USB2CAN/automatic-lane hold while selected
    direct_active = (direct and request == self.test_request and healthy and not self.driver_override and
                     self.test_can_health is not None and self.can_health(sm['pandaStates']) == self.test_can_health and
                     continuous and self.test_blocked == tuple(getattr(p, 'safetyTxBlocked', 0) for p in sm['pandaStates']) and
                     self.session.stock_available(now) and self.session.stock_direction == 0)
    if direct and not direct_active:
      self.test_until = min(self.test_until, now)  # no resumption after guard loss
    pulse_active = now < self.phase_until if self.test_setting in (11, 12) else now-self.direct_started < .2
    if direct_active and now >= self.direct_next and (not self.test_pulse or pulse_active):
      if self.test_setting in (11, 12, 13, 14):
        # At most one packet per new stock RX, bounded by the selected test duration.
        # This is a bounded parked phase trial, not a wire-time guarantee.
        for address in SPAS:
          received = self.stock_received.get(address, -math.inf)
          previous_rx, previous_tx, count = self.phase_sent.get(address, (-math.inf, -math.inf, 0))
          limit = 500 if self.test_setting in (13, 14) else 25
          if (count < limit and max(self.direct_started, previous_rx) < received <= now and
              now-received <= .005 and now-previous_tx >= .015 and (address == 0x165 or 0x165 in self.phase_sent)):
            counter = (self.session.stock[address].counter+1) % 256 if count == 0 else self.direct_counter[address]
            sends.append(frame(address, counter, direction, self.session.bus))
            self.direct_counter[address] = (counter+1) % 256
            self.phase_sent[address] = (received, now, count+1)
      else:
        sends.extend(frame(a, self.direct_counter[a], direction, self.session.bus) for a in SPAS)
        self.direct_counter = {a: (c+1) % 256 for a, c in self.direct_counter.items()}
        self.direct_next = now+.02
    if (direct_active or self.session.state == 'active') and self.test_request is not None and self.test_pulse:
      if self.pulse_started is None:
        self.pulse_started = now
      self.lamp_confirmed |= ((direction == 'left' and cs.leftBlinker and not cs.rightBlinker) or
                              (direction == 'right' and cs.rightBlinker and not cs.leftBlinker))
      if self.lamp_confirmed and self.test_hold:
        self.hold_value = 2 if direction == 'left' else 3
        if self.test_setting in (11, 12) and not self.phase_confirmed:
          self.phase_until = min(self.phase_until, now+.1)
          self.phase_confirmed = True
      if not direct and now-self.pulse_started >= .2:
        # Keep the SPAS session alive at its normal cadence, but remove the
        # directional command. Only the existing confirmed 0x1EA hold remains.
        sends = [frame(m.address, m.dat[2], None, m.src) if m.address == 0x16A else m for m in sends]
    self.status = ('parked_direct' if direct_active else 'parked_direct_ended') if direct else self.session.reason or self.session.state
    if self.worker is not None and now >= self.feedback_at:
      self.worker.send({'stamp': now, 'accepted_id': self.session.request if self.session.state == 'active' else None,
                        'available': healthy and not self.test_setting and source not in ('nav', 'phone')
                        and self.nav.session_source is None
                        and (self.session.stock_available(now) or self.session.state == 'active'),
                        'state': 'driver_override' if self.driver_override else 'ready' if self.session.state == 'active' else 'waiting'})
      self.feedback_at = now+.05
    if self.test_request is not None and self.web_feedback_stamp is None and self.session.state in ('idle', 'failed') and now >= self.test_until:
      self.test_request = None
      self.web_active = False
    return sends
