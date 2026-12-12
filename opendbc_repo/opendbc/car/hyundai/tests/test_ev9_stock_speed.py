import unittest

from opendbc.car import structs
from opendbc.car.hyundai.values import CAR, HyundaiFlags, cruise_speed_source


class TestEV9CruiseSpeed(unittest.TestCase):
  def test_stock_speed_source(self):
    route_flags = 16787969
    cases = [
      (CAR.KIA_EV9, route_flags, True, 1),
      (CAR.KIA_EV9, route_flags, False, 0),
      (CAR.KIA_EV9, route_flags | HyundaiFlags.CANFD_CAMERA_SCC, True, 0),
      (CAR.KIA_EV9, route_flags | HyundaiFlags.CANFD_ALT_BUTTONS, True, 0),
      (CAR.KIA_EV6, route_flags, True, 0),
    ]
    for platform, flags, stock, expected in cases:
      with self.subTest(platform=platform, flags=flags, stock=stock):
        cp = structs.CarParams.new_message(carFingerprint=platform, flags=int(flags),
                                           pcmCruise=stock, openpilotLongitudinalControl=not stock)
        for configured in range(4):
          self.assertEqual(cruise_speed_source(cp, configured), 1 if expected else configured)
