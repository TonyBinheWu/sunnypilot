from types import SimpleNamespace

import pytest

from opendbc.car import car_helpers
from opendbc.car.structs import CarParams
from opendbc.car.vin import VIN_UNKNOWN


def test_skip_fw_query_keeps_can_fingerprint(monkeypatch):
  fingerprint = {0: {0x123: 8}, 1: {}, 2: {}, 3: {}, 4: {}, 5: {}, 6: {}, 7: {}}
  obd_multiplexing = []

  def unexpected_query(*args, **kwargs):
    raise AssertionError("active vehicle query was called")

  monkeypatch.setattr(car_helpers, "get_vin", unexpected_query)
  monkeypatch.setattr(car_helpers, "get_present_ecus", unexpected_query)
  monkeypatch.setattr(car_helpers, "get_fw_versions_ordered", unexpected_query)
  monkeypatch.setattr(car_helpers, "can_fingerprint", lambda can_recv: (None, fingerprint))

  result = car_helpers.fingerprint(lambda **kwargs: [], lambda msg: None, obd_multiplexing.append, 1, None, skip_fw_query=True)

  assert result[1] == fingerprint
  assert result[2] == VIN_UNKNOWN
  assert result[3] == []
  assert obd_multiplexing == [False]


@pytest.mark.parametrize(("forced_candidate", "expected_candidate", "expected_skip", "expected_source"), [
  ("FORCED_CAR", "FORCED_CAR", True, CarParams.FingerprintSource.fixed),
  (None, "AUTO_CAR", False, CarParams.FingerprintSource.can),
])
def test_only_valid_manual_selection_skips_fw_query(monkeypatch, forced_candidate, expected_candidate, expected_skip, expected_source):
  fingerprint = {0: {0xA0: 24, 0xEA: 24, 0x175: 24}}  # Hyundai/Kia/Genesis vehicle bus
  fingerprint_args = {}

  class FakeParams:
    def get(self, key):
      return "Selected Car" if key == "CarSelected3" else ""

    def put(self, key, value):
      pass

  class FakeCarInterface:
    @staticmethod
    def get_params(candidate, fingerprints, car_fw, alpha_long_allowed, is_release, docs):
      return SimpleNamespace(carFingerprint=candidate)

    def __init__(self, CP):
      self.CP = CP

  def fake_fingerprint(*args, **kwargs):
    fingerprint_args.update(kwargs)
    return "AUTO_CAR", fingerprint, VIN_UNKNOWN, [], CarParams.FingerprintSource.can, True

  monkeypatch.setattr(car_helpers, "Params", FakeParams)
  monkeypatch.setattr(car_helpers, "get_selected_car_platform", lambda selected_car: forced_candidate)
  monkeypatch.setattr(car_helpers, "fingerprint", fake_fingerprint)
  monkeypatch.setattr(car_helpers, "interfaces", {"FORCED_CAR": FakeCarInterface, "AUTO_CAR": FakeCarInterface})

  CI = car_helpers.get_car(lambda **kwargs: [], lambda msg: None, lambda enabled: None, False, False)

  assert fingerprint_args["skip_fw_query"] is expected_skip
  assert CI.CP.carFingerprint == expected_candidate
  assert CI.CP.fingerprintSource == expected_source
  assert CI.CP.carFw == []
  assert CI.CP.carVin == VIN_UNKNOWN


# What answered on a RAV4 Hybrid whose Panda hung while the OBD port was switched: (address, sub address, bus)
RAV4_ECUS = {(1880, 109, 0), (1848, None, 0), (2010, None, 0), (1800, None, 0), (1979, None, 0), (1998, None, 0), (1976, None, 0),
             (1961, None, 0), (1996, None, 0), (1880, 15, 0), (1945, None, 0)}


@pytest.mark.parametrize(("heard_at", "first", "ecus", "expected", "asked"), [
  (1, 0, RAV4_ECUS, "TOYOTA_RAV4_TSS2", 1),
  (3, 0, RAV4_ECUS, "TOYOTA_RAV4_TSS2", 3),
  (9, 0, RAV4_ECUS, None, 3),                 # never answers
  (1, 1, RAV4_ECUS, "TOYOTA_RAV4_TSS2", 0),   # known at the first time
  (1, 0, set(), None, 0),                     # nothing there
  (1, 0, {(0x7d8, None, 1), (0x7cc, None, 1), (0x7dc, None, 1)}, None, 0),  # only behind the switched bus
])
def test_lost_firmware_versions_are_asked_for_again_without_switching(monkeypatch, heard_at, first, ecus, expected, asked):
  from opendbc.car import fw_versions
  from opendbc.car.toyota.fingerprints import FW_VERSIONS
  versions = [CarParams.CarFw(ecu=ecu, fwVersion=fws[0], address=addr, subAddress=sub or 0, brand="toyota")
              for (ecu, addr, sub), fws in FW_VERSIONS["TOYOTA_RAV4_TSS2"].items()]
  switched, queries = [], []

  def query(can_recv, can_send, set_obd, query_brand=None, **kwargs):
    set_obd(True)
    queries.append(query_brand)
    return versions if len(queries) >= heard_at else []

  monkeypatch.setattr(car_helpers, "get_vin", lambda *args: (0x7e8, 0, VIN_UNKNOWN))
  monkeypatch.setattr(car_helpers, "get_present_ecus", lambda *args, **kwargs: ecus)
  monkeypatch.setattr(car_helpers, "get_fw_versions_ordered", lambda *args, **kwargs: versions if first else [])
  monkeypatch.setattr(car_helpers, "can_fingerprint", lambda can_recv: (None, {0: {}}))
  monkeypatch.setattr(fw_versions, "get_fw_versions", query)

  candidate, _, _, car_fw, source, exact = car_helpers.fingerprint(lambda **kwargs: [], lambda msg: None, switched.append, 1, None)

  assert candidate == expected and queries == ["toyota"] * asked
  assert switched == [True, False]  # the OBD port is left alone from then on
  assert (source == CarParams.FingerprintSource.fw) == (expected is not None) and len(car_fw) == (len(versions) if expected else 0)
