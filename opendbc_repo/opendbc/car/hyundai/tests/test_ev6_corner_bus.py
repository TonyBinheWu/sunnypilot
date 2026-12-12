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
