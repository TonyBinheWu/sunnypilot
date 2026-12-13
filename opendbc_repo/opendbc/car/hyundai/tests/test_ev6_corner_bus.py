import unittest
from types import SimpleNamespace

from opendbc.car.hyundai.radar_interface import EV6Corner180Parser, corner_180_buses
from opendbc.car.hyundai.values import CAR


class TestEV6CornerBus(unittest.TestCase):
  def setUp(self):
    self.addresses = range(0x180, 0x185)
    self.parser = EV6Corner180Parser([(addr, 33) for addr in self.addresses], (0, 2))
    self.time = 1_000_000_000

  def scan(self, sources, period=30_000_000):
    self.time += period
    frames = [(addr, bytes(size), bus) for bus, addresses, size in sources for addr in addresses]
    return self.parser.update([(self.time, frames)])

  def test_prefer_acan_for_simultaneous_complete_scans(self):
    for _ in range(5):
      self.scan([(2, self.addresses, 32), (0, self.addresses, 32)])
    self.assertEqual(self.parser.bus, 0)
    self.assertTrue(self.parser.can_valid)

  def test_select_cam_then_preserve_loss_detection(self):
    for _ in range(4):
      self.scan([(0, [0x180], 8), (2, self.addresses, 32)])
    self.assertTrue(self.parser.can_valid)
    self.assertEqual(self.parser.bus, 2)
    for _ in range(50):
      self.scan([(0, self.addresses, 32), (2, self.addresses[:-1], 32), (2, [0x184], 8)])
      valid = self.parser.can_valid
    self.assertFalse(valid)
    self.assertEqual(self.parser.bus, 2)

  def test_reject_partial_split_slow_scans_and_echo(self):
    for _ in range(10):
      self.scan([(0, self.addresses[:2], 32), (2, self.addresses[2:], 32), (128, self.addresses, 32)])
    for _ in range(10):
      self.scan([(0, self.addresses, 32)], period=200_000_000)
    self.assertFalse(self.parser.can_valid)
    self.assertFalse(self.parser.selected)

  def test_platform_and_harness_scope(self):
    can = SimpleNamespace(ACAN=4, CAM=6)
    self.assertEqual(corner_180_buses(CAR.KIA_EV6, True, can), (4, 6))
    self.assertEqual(corner_180_buses(CAR.KIA_EV6, False, can), (4,))
    self.assertEqual(corner_180_buses(CAR.HYUNDAI_IONIQ_5, True, can), (4,))


class TestEV6HarnessRouting(unittest.TestCase):
  def make_parser(self, harness, buses, special=0, steering=False, extra=None):
    from unittest.mock import patch
    from opendbc.car import gen_empty_fingerprint
    from opendbc.car.hyundai import hyundaicanfd, interface
    from opendbc.car.hyundai.radar_interface import get_corner_object_180_can_parser
    from opendbc.car.hyundai.values import HyundaiExtFlags, HyundaiFlags

    fp = gen_empty_fingerprint()
    if steering:
      fp[2][0x50] = 16
    for bus in buses:
      fp[bus].update(dict.fromkeys(range(0x180, 0x185), 32))
    for bus, entries in (extra or {}).items():
      fp[bus].update(entries)
    settings = SimpleNamespace(get_int=lambda k: {'CanfdHDA2': harness, 'HyundaiCameraSCC': special}.get(k, 0),
                               get_bool=lambda k: False)
    with patch.object(interface, 'Params', return_value=settings), patch.object(hyundaicanfd, 'Params', return_value=settings):
      cp = interface.CarInterface.get_params(CAR.KIA_EV6, fp, [], False, False, False)
      self.assertEqual(bool(cp.flags & HyundaiFlags.CANFD_HDA2), harness == 1 or (harness == 2 and steering))
      return get_corner_object_180_can_parser(cp, bool(cp.extFlags & HyundaiExtFlags.CORNER_RADAR_OBJECTS_180))

  def test_fingerprint_survives_competing_startup_scans(self):
    for harness, special, source, other in [(1, 0, 2, 0), (1, 0, 0, 2), (1, 1, 2, 1), (1, 1, 1, 2), (2, 0, 2, 0)]:
      with self.subTest(harness=harness, special=special, source=source):
        parser = self.make_parser(harness, [source], special, steering=True)
        for i in range(30):
          bus = other if i < 4 or i >= 10 else source
          frames = [(addr, bytes(32), bus) for addr in range(0x180, 0x185)]
          parser.update([(1_000_000_000 + i * 30_000_000, frames)])
          valid = parser.can_valid
          if i < 6:
            self.assertFalse(valid)
          if i == 9:
            self.assertTrue(valid)
        self.assertEqual(parser.bus, source)
        self.assertFalse(valid)

  def test_camera_and_auto_default_use_acan_only(self):
    for harness in (0, 2):
      self.assertIsNone(self.make_parser(harness, [2]))
      self.assertEqual(self.make_parser(harness, [1]).bus, 1)

  def test_split_or_wrong_length_fingerprint_cannot_select_receiver(self):
    partial = {0: {0x180: 32, 0x181: 32}, 2: {0x180: 8, 0x181: 32, 0x182: 32, 0x183: 32, 0x184: 32}}
    self.assertIsNone(self.make_parser(1, [], extra=partial))
    parser = self.make_parser(1, [2], extra={0: {0x180: 8}})
    self.assertEqual(set(parser.histories), {2})

  def test_two_complete_buses_keep_original_qualification(self):
    parser = self.make_parser(1, [0, 2])
    self.assertEqual(set(parser.histories), {0, 2})
    self.assertFalse(parser.can_valid)
