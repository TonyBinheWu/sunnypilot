from types import SimpleNamespace as NS

import pytest

from opendbc.car.hyundai.values import HyundaiFlags
from opendbc.car.hyundai.carcontroller import calculate_canfd_jerk_limits
from opendbc.car.hyundai.hyundaicanfd import apply_accel_jerk_limit
from openpilot.cereal import log
from openpilot.selfdrive.controls.lib import phone_creep as pc

DT = .01


def cp(**kind):
  return NS(**{
    'carFingerprint': 'KIA_EV6', 'flags': int(HyundaiFlags.CANFD), 'openpilotLongitudinalControl': True, 'passive': False,
    'dashcamOnly': False} | kind)


class Params:
  def __init__(self, on=True):
    self.on = on

  def get_bool(self, key):
    return self.on and key == pc.PARAM


class Car:
  """Follows the request late and with a slope, with the ramp of the car's own cruise message. It lets go of its hold
  late and then jumps, as an EV6 and an EV9 did in recordings. The phone is a button and a connection with a delay."""
  def __init__(self, tmp_path, slope=0., lag=.25, delay=.05, on=True, **kind):
    self.creep, self.link = pc.PhoneCreep(cp(**kind), Params(on), tmp_path), pc.PhoneLink(tmp_path)
    self.now, self.v, self.a, self.x, self.slope, self.lag, self.delay = 100., 0., 0., 0., slope, lag, delay
    self.enabled, self.hold, self.press, self.connected, self.sent = False, False, 0, True, -1.
    self.cs = NS(canValid=True, canTimeout=False, vEgo=0., aEgo=0., standstill=True, brakePressed=True, gasPressed=False, gearShifter='drive', doorOpen=False,
                 seatbeltUnlatched=False, parkingBrake=False, brakeHoldActive=False, stockAeb=False, stockFcw=False)
    self.value, self.tick = 0., 0
    self.holds, self.letting, self.jump = True, 0., 0.
    self.lead, self.command, self.fastest = NS(status=False, dRel=0.), None, 0.

  def run(self, seconds):
    for _ in range(round(seconds / DT)):
      self.now += DT
      if self.connected and self.now - self.sent >= .05:
        self.sent = self.now
        self.link.tell(self.now - self.delay, self.press, self.hold)
      self.cs.vEgo, self.cs.aEgo, self.cs.standstill = self.v, self.a - self.slope if self.v else 0., self.v < .1
      if self.cs.brakePressed and self.v > .02:
        self.enabled = False  # as the Panda and selfdrived do
      self.command = self.creep.update(self.cs, self.enabled, self.enabled and not self.cs.gasPressed, self.lead, self.now)
      wanted, held, jerk = self.command if self.command and self.enabled else (0., False, 0.)
      self.tick += 1
      if self.tick % 2 == 0:
        self.value = apply_accel_jerk_limit(wanted, self.value, *calculate_canfd_jerk_limits(wanted, jerk, 0.))
      wanted = self.value
      if self.cs.brakePressed:
        wanted = -3.
      self.a += (wanted - self.a) * DT / self.lag
      if self.cs.brakePressed or held and self.v < .05:
        self.holds, self.letting, self.v = True, 0., 0.
      elif self.holds:
        self.letting += DT
        if self.letting > .7:
          self.holds, self.jump, self.a = False, .4, max(self.a, 0.)
      self.jump = max(0., self.jump - DT)
      push = self.a - self.slope + (.8 if self.jump else 0.)
      self.v = 0. if self.holds else max(0., self.v + push * DT)
      self.x += self.v * DT
      self.fastest = max(self.fastest, self.v)

  def drives(self, speed):
    self.holds, self.v = False, speed

  def engage(self):
    self.run(.3)
    self.enabled = True
    self.run(.2)
    self.cs.brakePressed = False
    self.run(.5)

  def push(self):
    self.press += 1
    self.hold = True

  def reason(self):
    return self.link.status(self.now)['reason']


@pytest.mark.parametrize('slope', [0., .3, -.3])  # m/s^2, 3 %
def test_it_creeps_while_the_button_is_held_and_stops_when_it_is_let_go(tmp_path, slope):
  car = Car(tmp_path, slope)
  car.engage()
  assert car.creep.session and car.x < .01
  car.push()
  car.run(6)
  car.run(6)
  assert car.v == pytest.approx(pc.SPEED, abs=.1) and car.fastest < (2.1 if slope >= 0 else 2.7) / 3.6 and car.link.status(car.now)['moving']
  before = car.x
  car.hold = False
  car.run(1.5)
  assert car.v == 0 and car.x - before < .5 and car.reason() == 'released'
  still = car.x
  car.run(20)
  assert car.x == still and car.command[:2] == (pc.BRAKE, True)
  car.push()
  car.run(5)
  assert car.x > still + .5


def test_a_lost_connection_stops_it_and_it_never_goes_on_to_the_set_speed(tmp_path):
  car = Car(tmp_path)
  car.engage()
  car.push()
  car.run(5)
  before, car.connected = car.x, False
  car.run(2)
  assert car.v == 0 and car.x - before < .7 and car.reason() == 'lost'
  car.run(60)
  assert car.command[:2] == (pc.BRAKE, True) and car.x - before < .7
  car.connected = True  # the same press does not go on
  car.run(2)
  assert car.v == 0
  car.push()
  car.run(3)
  assert car.v > .2


def test_old_messages_are_a_button_that_was_let_go(tmp_path):
  car = Car(tmp_path, delay=.5)
  car.link.tell(car.now, 0, False)  # a good connection while it is engaged
  car.delay = .05
  car.engage()
  car.delay = .5
  car.push()
  car.run(3)
  assert car.x < .01 and not car.link.status(car.now)['moving']


def test_the_time_told_may_be_early_and_counts_from_there(tmp_path):
  # The server tells when it sent the status that the phone answered, so a slow connection leaves less of GAP
  car = Car(tmp_path, delay=.2)
  car.engage()
  car.push()
  car.run(5)
  assert car.v > .2 and car.link.status(car.now)['moving']
  car.connected, before = False, car.now
  while car.command[0] != pc.BRAKE:
    car.run(DT)
  assert car.now - before < pc.GAP - .2 + pc.READ + .06 and car.creep.reason == 'lost'
  car.connected = True
  car.run(2)
  assert car.v == 0
  car.push()
  car.run(4)
  assert car.v > .2
  car.delay = .31  # the connection gets slower while the button is held
  car.run(.15)
  assert car.command[0] == pc.BRAKE and car.creep.reason == 'lost'


def test_a_server_that_hangs_with_the_button_held(tmp_path):
  car = Car(tmp_path)
  car.engage()
  car.push()
  car.run(5)
  car.connected, before = False, car.x  # its last word, 'held', stays in the file
  car.run(1.5)
  assert '"hold": true' in (tmp_path / 'request.json').read_text()
  assert car.v == 0 and car.x - before < .5 and car.reason() == 'lost'


def test_one_press_is_ten_metres(tmp_path):
  car = Car(tmp_path)
  car.engage()
  car.push()
  car.run(45)
  assert pc.FARTHEST - .1 < car.x < pc.FARTHEST + .5 and car.v == 0 and car.reason() == 'limit'


@pytest.mark.parametrize('name,value,reason', [
  ('gasPressed', True, 'gas'), ('doorOpen', True, 'door'), ('seatbeltUnlatched', True, 'belt'), ('gearShifter', 'neutral', 'gear'),
  ('parkingBrake', True, 'parking_brake'),
  ('brakeHoldActive', True, 'auto_hold'), ('stockAeb', True, 'aeb'), ('canValid', False, 'can'), ('canTimeout', True, 'can')])
def test_what_stops_it_and_it_takes_a_new_press(tmp_path, name, value, reason):
  car = Car(tmp_path)
  car.engage()
  car.push()
  car.run(4)
  good = getattr(car.cs, name)
  setattr(car.cs, name, value)
  car.run(.15)
  assert car.command[0] == pc.BRAKE and car.reason() == reason
  setattr(car.cs, name, good)
  car.run(3)
  assert car.v == 0
  car.push()
  car.run(3)
  assert car.v > .2


def test_the_brake_ends_it_for_good(tmp_path):
  car = Car(tmp_path)
  car.engage()
  car.push()
  car.run(4)
  car.cs.brakePressed = True
  car.run(1)
  assert car.command is None and not car.creep.session and car.v == 0
  assert car.reason() == 'need_engage'
  car.cs.brakePressed = False
  car.run(.1)
  assert car.command is None


def test_auto_hold_is_told_before_the_cruise_can_be_engaged(tmp_path):
  car = Car(tmp_path)
  car.run(.3)
  assert car.reason() == 'need_engage'
  car.cs.brakeHoldActive = True
  car.run(.2)
  assert car.reason() == 'auto_hold' and car.command is None


@pytest.mark.parametrize('after', [.2, .6, .7, .75, .8, .9, 1.1, 1.5, 2.])
@pytest.mark.parametrize('slope', [0., -.3])
def test_let_go_while_the_car_starts(tmp_path, after, slope):
  # The car lets go of its hold late, maybe only after the button was let go
  car = Car(tmp_path, slope, lag=.45)
  car.engage()
  car.push()
  car.run(after)
  before, car.hold = car.x, False
  car.run(3)
  assert car.v == 0 and car.x - before < .35


def test_uphill_it_asks_for_more_until_the_car_moves(tmp_path):
  car = Car(tmp_path, .6)  # 6 %
  car.engage()
  car.push()
  car.run(8)
  assert car.v == pytest.approx(pc.SPEED, abs=.1) and car.fastest < 2.1 / 3.6


def test_a_vehicle_close_ahead(tmp_path):
  car = Car(tmp_path)
  car.engage()
  car.lead = NS(status=True, dRel=2.)
  car.push()
  car.run(2)
  assert car.x < .01 and car.reason() == 'close'
  car.lead.dRel = 4.
  car.push()
  car.run(4)
  assert car.v > .2
  car.lead.dRel = 2.4
  car.run(1.5)
  assert car.v == 0 and car.reason() == 'close'


def test_too_fast_ends_the_press(tmp_path):
  car = Car(tmp_path)
  car.engage()
  car.push()
  car.run(3)
  car.drives(1.3)
  car.run(.05)
  assert car.command[0] == pc.BRAKE and car.reason() == 'fast'


def test_an_ordinary_cruise_is_not_touched(tmp_path):
  # without the phone
  car = Car(tmp_path)
  car.connected = False
  car.engage()
  assert car.command is None
  car.connected = True  # the phone comes later, and its button does nothing
  car.push()
  car.run(3)
  assert car.command is None and car.reason() == 'engaged_before'
  # with the phone, but engaged while the car drives
  car = Car(tmp_path)
  car.cs.brakePressed = False
  car.drives(5.)
  car.run(.3)
  car.enabled = True
  car.run(.3)
  assert car.command is None


@pytest.mark.parametrize('silent', [.31, .4, 2., 10., 50.])
def test_a_connection_that_hangs_while_the_cruise_is_engaged(tmp_path, silent):
  # It must not become an ordinary cruise that speeds up to the set speed
  car = Car(tmp_path)
  car.run(.3)
  car.connected = False
  car.run(silent)
  car.enabled = True
  car.run(.2)
  car.cs.brakePressed = False
  car.run(5)
  assert car.creep.session and car.command[:2] == (pc.BRAKE, True) and car.x == 0
  car.connected = True
  car.run(.2)
  car.push()
  car.run(4)
  assert car.v > .2


def test_a_connection_that_is_always_too_slow_only_keeps_the_car_standing(tmp_path):
  car = Car(tmp_path, delay=.4)
  car.engage()
  car.push()
  car.run(5)
  assert car.creep.session and car.x == 0


def test_engaged_while_the_car_still_rolls(tmp_path):
  car = Car(tmp_path)
  car.cs.brakePressed = False
  car.run(.2)
  car.drives(.8)
  car.enabled = True
  car.run(.05)
  assert car.creep.session
  car.run(2)
  assert car.v == 0


@pytest.mark.parametrize('text', ['', '{}', '{"heard": NaN, "press": 1, "hold": false}'])
def test_a_broken_file_while_the_cruise_is_engaged(tmp_path, text):
  car = Car(tmp_path)
  car.connected = False
  (tmp_path / 'request.json').write_text(text)
  car.engage()
  car.run(1)
  assert car.creep.session and car.x == 0


def test_the_phone_is_gone_after_it_was_locked_or_the_car_drove(tmp_path):
  car = Car(tmp_path)
  car.run(.3)
  car.connected = False
  car.link.clear()
  car.engage()
  assert car.command is None
  car = Car(tmp_path)
  car.cs.brakePressed = False
  car.run(.3)
  car.connected = False
  car.drives(5.)
  car.run(.1)
  car.v = 0.
  car.run(1)
  car.engage()
  assert car.command is None
  car = Car(tmp_path)
  car.run(.3)
  car.connected = False
  car.run(pc.THERE + 1)
  car.engage()
  assert car.command is None


def test_a_button_held_before_the_cruise_does_nothing(tmp_path):
  car = Car(tmp_path)
  car.push()
  car.engage()
  car.run(3)
  assert car.creep.session and car.x < .01


@pytest.mark.parametrize('kind', [
  {'on': False}, {'carFingerprint': 'KIA_EV9'}, {'openpilotLongitudinalControl': False}, {'flags': 0}, {'passive': True}])
def test_it_is_off_for_everybody_else(tmp_path, kind):
  car = Car(tmp_path, **kind)
  car.engage()
  car.push()
  car.run(1)
  assert car.command is None and car.link.status(car.now) is None


@pytest.mark.parametrize('text', [
  '', '[]', '{"heard": "x", "press": 1, "hold": true}', '{"heard": 100.0, "press": 1.5, "hold": true}',
  '{"heard": NaN, "press": 9, "hold": true}'])
def test_nonsense_in_the_file_is_a_button_that_was_let_go(tmp_path, text):
  car = Car(tmp_path)
  car.engage()
  car.push()
  car.run(3)
  car.connected = False
  (tmp_path / 'request.json').write_text(text)
  car.run(.1)
  assert car.command[0] == pc.BRAKE


@pytest.mark.parametrize('command,accel,state', [
  ((.3, False, 0.), .3, 'pid'), ((-1.5, True, -5.), -1.5, 'stopping'), ((9., False, 0.), 2., 'pid'), ((-9., True, -5.), -3., 'stopping')])
def test_controlsd_lets_the_driver_steer_and_keeps_the_limits(command, accel, state):
  from openpilot.selfdrive.controls.tests.test_lateral_startup_control import control_fixture
  control, step = control_fixture()
  control.CP = control.CP.as_builder()
  control.CP.openpilotLongitudinalControl = True
  selfdrive = control.sm['selfdriveState']
  selfdrive.enabled = selfdrive.active = True
  control.sm['carState'].vEgo = 1.
  cc, _ = step()
  cc, _ = step()
  assert cc.longActive and cc.actuators.accel == 0  # the planner of the fixture
  control.phone_creep = NS(update=lambda cs, enabled, active, lead: command)
  cc, _ = step()
  assert cc.actuators.accel == pytest.approx(accel) and str(cc.actuators.longControlState) == state
  assert cc.actuators.jerk == command[2] and cc.enabled and not cc.latActive and cc.actuators.torque == 0
  control.sm['onroadEvents'] = [log.OnroadEvent.new_message(name='pandaCanFault')]  # faults go first
  cc, _ = step()
  assert not cc.enabled and not cc.longActive and cc.actuators.accel == 0
