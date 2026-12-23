"""The startup CAN layout decides whether a harness selection can work. No device writes."""
import pytest

from opendbc.car import car_helpers, gen_empty_fingerprint
from opendbc.car.hyundai import harness, hyundaicanfd, interface
from opendbc.car.hyundai.values import CAR, HyundaiFlags
from opendbc.car.structs import CarParams
from opendbc.car.toyota.values import CAR as TOYOTA
from opendbc.car.vin import VIN_UNKNOWN

VEHICLE = {0x35: 32, 0x60: 32, 0xA0: 24, 0xEA: 24, 0x125: 16, 0x130: 16, 0x175: 24, 0x1AA: 16, 0x1CF: 8}
CAMERA = {0x50: 16, 0x2A4: 24}
INTERFACES = dict(car_helpers.interfaces)
KIA_EV6 = "Kia EV6 (with HDA II) 2022-24"


def layout(name, offset=0):
  fp = gen_empty_fingerprint()
  if name == "hda1":           # vehicle on 0, no HDA II steering message on the radar side
    fp[offset].update(VEHICLE)
    fp[offset + 1].update({0x100: 24})
    fp[offset + 2].update({0x12A: 16, 0x1A0: 32})
  elif name == "hda2":         # vehicle on 1, camera on 0/2 while the relay is closed
    fp[offset].update(CAMERA)
    fp[offset + 1].update(VEHICLE)
    fp[offset + 2].update(CAMERA)
  elif name == "hda2_scc":     # rewired SCC: vehicle on 0/2, camera steering on 1
    fp[offset].update(VEHICLE)
    fp[offset + 1].update(CAMERA)
    fp[offset + 2].update(VEHICLE | {0x1A0: 32})
  return fp


class Device:
  """Small typed parameter store shared by every module under test."""
  def __init__(self, **values):
    self.values = {"HyundaiCameraSCC": 0, "CanfdHDA2": 2, "CarSelected3": KIA_EV6} | values
    self.writes = {}

  def __call__(self, *args):
    return self

  def get(self, key, **kwargs): return self.values.get(key, "")
  def get_int(self, key): return int(self.values.get(key) or 0)
  def get_bool(self, key): return bool(self.values.get(key))

  def put(self, key, value): self.values[key] = value
  put_bool = put

  def put_int(self, key, value):
    self.values[key] = self.writes[key] = value


def start(monkeypatch, fp, *, auto=None, car=CAR.KIA_EV6, **values):
  """Run the real selection and interface configuration, stopping before the car is driven."""
  device = Device(**values)
  from opendbc.car import interfaces as base
  for module in (car_helpers, interface, hyundaicanfd, base):
    monkeypatch.setattr(module, "Params", device)
  monkeypatch.setattr(car_helpers, "apply_vehicle_profile", lambda params, brand: brand == "hyundai")
  calls = []

  def fingerprint(*args, skip_fw_query, **kwargs):
    calls.append(skip_fw_query)
    return None if skip_fw_query else auto, fp, VIN_UNKNOWN, [], CarParams.FingerprintSource.can, True

  monkeypatch.setattr(car_helpers, "fingerprint", fingerprint)

  class Interface:
    get_params = staticmethod(INTERFACES[auto or car].get_params)

    def __init__(self, CP):
      self.CP = CP

  mock = INTERFACES["MOCK"]
  monkeypatch.setattr(car_helpers, "interfaces", {car: Interface, auto: Interface, "MOCK": type("Mock", (), {
    "get_params": staticmethod(mock.get_params), "__init__": lambda self, CP: setattr(self, "CP", CP)})})
  return car_helpers.get_car(None, None, None, False, False).CP, device, calls


@pytest.mark.parametrize("offset", (0, 4))
@pytest.mark.parametrize("name,scc,hda", [
  ("hda1", 0, 0), ("hda1", 0, 2), ("hda1", 1, 0), ("hda1", 3, 2),
  ("hda2", 0, 0), ("hda2", 0, 1), ("hda2", 0, 2),
  ("hda2_scc", 0, 0), ("hda2_scc", 0, 2), ("hda2_scc", 1, 1), ("hda2_scc", 1, 2), ("hda2_scc", 2, 1), ("hda2_scc", 3, 1),
])
def test_selections_that_receive_the_vehicle_are_never_changed(monkeypatch, name, scc, hda, offset):
  cp, device, _ = start(monkeypatch, layout(name, offset), HyundaiCameraSCC=scc, CanfdHDA2=hda)
  assert not device.writes and not cp.dashcamOnly
  assert hyundaicanfd.CanBus(cp).ECAN == offset + (1 if name == "hda2" else 0)


@pytest.mark.parametrize("scc,hda", [(1, 1), (1, 2), (2, 1), (3, 1), (1, 0)])
def test_unmodified_hda2_wiring_recovers_from_a_modified_selection(monkeypatch, scc, hda):
  cp, device, _ = start(monkeypatch, layout("hda2"), HyundaiCameraSCC=scc, CanfdHDA2=hda)
  assert device.writes == {"HyundaiCameraSCC": 0, "CanfdHDA2": 2}
  assert not cp.dashcamOnly and cp.flags & HyundaiFlags.CANFD_HDA2 and not cp.flags & HyundaiFlags.CAMERA_SCC
  assert not cp.openpilotLongitudinalControl  # a correction never turns longitudinal control on
  assert hyundaicanfd.CanBus(cp).ECAN == 1


def test_hda1_recovers_from_an_adas_unit_selection(monkeypatch):
  cp, device, _ = start(monkeypatch, layout("hda1"), CanfdHDA2=1)
  assert device.writes == {"CanfdHDA2": 0}
  assert not cp.dashcamOnly and not cp.flags & HyundaiFlags.CANFD_HDA2


def test_ambiguous_wiring_stays_passive_without_guessing(monkeypatch):
  # Rewired SCC and a conventional connection look alike here. Neither may be assumed.
  cp, device, _ = start(monkeypatch, layout("hda2_scc"), CanfdHDA2=1)
  assert cp.dashcamOnly and not device.writes

  fp = layout("hda2")
  fp[0], fp[2] = {}, {}  # the camera does not confirm HDA II
  cp, device, _ = start(monkeypatch, fp, HyundaiCameraSCC=1, CanfdHDA2=1)
  assert cp.dashcamOnly and not device.writes


@pytest.mark.parametrize("addr", harness.CANFD_VEHICLE)
def test_incomplete_evidence_keeps_the_previous_behavior(monkeypatch, addr):
  fp = layout("hda2")
  del fp[1][addr]
  cp, device, _ = start(monkeypatch, fp, HyundaiCameraSCC=1, CanfdHDA2=1)
  assert not device.writes and not cp.dashcamOnly


def test_selected_car_needs_hkg_traffic(monkeypatch):
  toyota = gen_empty_fingerprint()
  toyota[0] = {0x25: 8, 0xAA: 8, 0x260: 8, 0x2E4: 5, 0x1D2: 8}
  cp, _, calls = start(monkeypatch, toyota, auto=TOYOTA.TOYOTA_COROLLA_TSS2)
  assert cp.carFingerprint == TOYOTA.TOYOTA_COROLLA_TSS2 and calls == [True, False]
  cp, _, calls = start(monkeypatch, toyota)
  assert cp.brand == "mock" and calls == [True, False]
  cp, _, calls = start(monkeypatch, layout("hda2"))
  assert cp.carFingerprint == CAR.KIA_EV6 and calls == [True]


def test_classic_can_is_hkg_traffic():
  assert harness.is_hkg_traffic({0: {0x220: 8, 0x251: 8, 0x386: 8, 0x4F1: 4}})
  assert not harness.is_hkg_traffic({0: {0x220: 8, 0x251: 8, 0x386: 5}})
  assert not harness.is_hkg_traffic({})
