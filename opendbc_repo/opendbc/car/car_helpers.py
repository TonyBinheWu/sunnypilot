import os
import time
from urllib.parse import urlsplit

from opendbc.car import gen_empty_fingerprint
from opendbc.car.can_definitions import CanRecvCallable, CanSendCallable
from opendbc.car.carlog import carlog
from opendbc.car.structs import CarParams, CarParamsT
from opendbc.car.fingerprints import eliminate_incompatible_cars, all_legacy_fingerprint_cars
from opendbc.car.fw_versions import ObdCallback, get_fw_versions_ordered, get_lost_fw_versions, get_present_ecus, match_fw_to_car
from opendbc.car.hyundai import harness
from opendbc.car.hyundai.hyundaicanfd import CanBus as HyundaiCanBus
from opendbc.car.hyundai.values import CAR as HYUNDAI, CAMERA_SCC_CAR, CANFD_CAR, CANFD_RADAR_SCC_CAR, CANFD_UNSUPPORTED_LONGITUDINAL_CAR, UNSUPPORTED_LONGITUDINAL_CAR
from opendbc.car.mock.values import CAR as MOCK
from opendbc.car.selected_car import get_selected_car_platform
from opendbc.car.values import BRANDS
from opendbc.car.vin import get_vin, is_valid_vin, VIN_UNKNOWN

from openpilot.common.driving_planner import auto_alpha_candidate
from openpilot.common.params import Params
from openpilot.common.vehicle_profile import apply_vehicle_profile
from openpilot.common.vehicle_settings import StartOfDrive


FRAME_FINGERPRINT = 100  # 1s
LOST_FW_TRIES = 3
# Selected by hand, these follow the owner's own Alpha longitudinal switch. That switch warns that stock AEB is lost.
MANUAL_ALPHA_CAR = {HYUNDAI.HYUNDAI_CUSTIN_1ST_GEN}
MANUAL_ALPHA_NAMES = {"Hyundai Tucson 2022"}  # one entry of a platform that other model years share


def format_git_source(remote: str | None, branch: str | None) -> str:
  remote = remote or ""
  # Normalize SCP-style SSH remotes as well as HTTPS/SSH URLs; never log credentials.
  if "://" not in remote:
    remote = "ssh://" + remote.replace(":", "/", 1)
  try:
    parsed = urlsplit(remote)
    parts = parsed.path.strip("/").split("/")
    owner = parts[0] if parsed.hostname and len(parts) >= 2 else "unknown"
  except ValueError:
    owner = "unknown"
  return f"{owner}/{branch or 'unknown'}"


def load_interfaces(brand_names):
  ret = {}
  for brand_name in brand_names:
    path = f'opendbc.car.{brand_name}'
    CarInterface = __import__(path + '.interface', fromlist=['CarInterface']).CarInterface
    for model_name in brand_names[brand_name]:
      ret[model_name] = CarInterface
  return ret


def _get_interface_names() -> dict[str, list[str]]:
  # returns a dict of brand name and its respective models
  brand_names = {}
  for brand in BRANDS:
    brand_name = brand.__module__.split('.')[-2]
    brand_names[brand_name] = [model.value for model in brand]

  return brand_names


# imports from directory opendbc/car/<name>/
interface_names = _get_interface_names()
interfaces = load_interfaces(interface_names)


def can_fingerprint(can_recv: CanRecvCallable) -> tuple[str | None, dict[int, dict]]:
  finger = gen_empty_fingerprint()
  candidate_cars = {i: all_legacy_fingerprint_cars() for i in [0, 1]}  # attempt fingerprint on both bus 0 and 1
  frame = 0
  car_fingerprint = None
  done = False

  while not done:
    # can_recv(wait_for_one=True) may return zero or multiple packets, so we increment frame for each one we receive
    can_packets = can_recv(wait_for_one=True)
    for can_packet in can_packets:
      for can in can_packet:
        # The fingerprint dict is generated for all buses, this way the car interface
        # can use it to detect a (valid) multipanda setup and initialize accordingly
        if can.src < 128:
          if can.src not in finger:
            finger[can.src] = {}
          finger[can.src][can.address] = len(can.dat)

        for b in candidate_cars:
          # Ignore extended messages and VIN query response.
          if can.src == b and can.address < 0x800 and can.address not in (0x7df, 0x7e0, 0x7e8):
            candidate_cars[b] = eliminate_incompatible_cars(can, candidate_cars[b])

      # if we only have one car choice and the time since we got our first
      # message has elapsed, exit
      for b in candidate_cars:
        if len(candidate_cars[b]) == 1 and frame > FRAME_FINGERPRINT:
          # fingerprint done
          car_fingerprint = candidate_cars[b][0]

      # bail if no cars left or we've been waiting for more than 2s
      failed = (all(len(cc) == 0 for cc in candidate_cars.values()) and frame > FRAME_FINGERPRINT) or frame > 200
      succeeded = car_fingerprint is not None
      done = failed or succeeded

      frame += 1

  return car_fingerprint, finger


# **** for use live only ****
def fingerprint(can_recv: CanRecvCallable, can_send: CanSendCallable, set_obd_multiplexing: ObdCallback, num_pandas: int,
                cached_params: CarParamsT | None, skip_fw_query: bool = False) -> tuple[str | None, dict, str, list[CarParams.CarFw],
                                                                                      CarParams.FingerprintSource, bool]:
  fixed_fingerprint = os.environ.get('FINGERPRINT', "")
  skip_fw_query = skip_fw_query or bool(fixed_fingerprint) or bool(os.environ.get('SKIP_FW_QUERY', False))
  disable_fw_cache = os.environ.get('DISABLE_FW_CACHE', False)
  ecu_rx_addrs = set()

  start_time = time.monotonic()
  if not skip_fw_query:
    if cached_params is not None and cached_params.brand != "mock" and len(cached_params.carFw) > 0 and \
       cached_params.carVin is not VIN_UNKNOWN and not disable_fw_cache:
      carlog.warning("Using cached CarParams")
      vin_rx_addr, vin_rx_bus, vin = -1, -1, cached_params.carVin
      car_fw = list(cached_params.carFw)
      cached = True
    else:
      carlog.warning("Getting VIN & FW versions")
      # enable OBD multiplexing for VIN query
      # NOTE: this takes ~0.1s and is relied on to allow sendcan subscriber to connect in time
      set_obd_multiplexing(True)
      # VIN query only reliably works through OBDII
      vin_rx_addr, vin_rx_bus, vin = get_vin(can_recv, can_send, (0, 1))
      ecu_rx_addrs = get_present_ecus(can_recv, can_send, set_obd_multiplexing, num_pandas=num_pandas)
      car_fw = get_fw_versions_ordered(can_recv, can_send, set_obd_multiplexing, vin, ecu_rx_addrs, num_pandas=num_pandas)
      cached = False

    exact_fw_match, fw_candidates = match_fw_to_car(car_fw, vin)
  else:
    carlog.warning("Skipping VIN & FW query")
    vin_rx_addr, vin_rx_bus, vin = -1, -1, VIN_UNKNOWN
    exact_fw_match, fw_candidates, car_fw = True, set(), []
    cached = False

  if not is_valid_vin(vin):
    carlog.error({"event": "Malformed VIN", "vin": vin})
    vin = VIN_UNKNOWN
  carlog.warning("VIN %s", vin)

  # disable OBD multiplexing for CAN fingerprinting and potential ECU knockouts
  set_obd_multiplexing(False)

  fw_query_time = time.monotonic() - start_time

  # CAN fingerprint
  # drain CAN socket so we get the latest messages
  can_recv()
  car_fingerprint, finger = can_fingerprint(can_recv)

  exact_match = True
  source = CarParams.FingerprintSource.can

  # ECUs answered but nothing matches: the Panda can hang for seconds each time the OBD port is switched, and every query
  # of that time is lost (RAV4 Hybrid on a C4, 2027-01). Ask again now, on the car's own bus and without switching.
  if not skip_fw_query and not cached and car_fingerprint is None and not fw_candidates:
    for _ in range(LOST_FW_TRIES):
      found = get_lost_fw_versions(can_recv, can_send, vin, ecu_rx_addrs, num_pandas=num_pandas)
      if found is None:
        break
      exact_found, candidates = match_fw_to_car(found, vin)
      if len(found) > len(car_fw):
        car_fw = found
      if len(candidates) == 1:
        car_fw, exact_fw_match, fw_candidates = found, exact_found, candidates
        carlog.error({"event": "recognized by asking again", "fw_count": len(found)})
        break

  # If FW query returns exactly 1 candidate, use it
  if len(fw_candidates) == 1:
    car_fingerprint = list(fw_candidates)[0]
    source = CarParams.FingerprintSource.fw
    exact_match = exact_fw_match

  if fixed_fingerprint:
    car_fingerprint = fixed_fingerprint
    source = CarParams.FingerprintSource.fixed

  carlog.error({"event": "fingerprinted", "car_fingerprint": str(car_fingerprint), "source": source, "fuzzy": not exact_match,
                "cached": cached, "fw_count": len(car_fw), "ecu_responses": list(ecu_rx_addrs), "vin_rx_addr": vin_rx_addr,
                "vin_rx_bus": vin_rx_bus, "fingerprints": repr(finger), "fw_query_time": fw_query_time})

  return car_fingerprint, finger, vin, car_fw, source, exact_match


def get_brand(candidate: str) -> str:
  return next((brand for brand, models in interface_names.items() if candidate in models), "mock")


def check_canfd_harness(CP, get_params, fingerprints, params):
  """Correct a harness selection that cannot work, or keep the car passive with a clear message."""
  can = HyundaiCanBus(CP)
  changes = harness.correction(fingerprints, can)
  if changes:
    previous = {key: params.get_int(key) for key in changes}
    for key, value in changes.items():
      params.put_int(key, value)
    CP = get_params()
    can = HyundaiCanBus(CP)
    carlog.error({"event": "canfd harness corrected", "previous": previous, "settings": changes})
  if not harness.selection_works(fingerprints, can):
    carlog.error({"event": "canfd harness mismatch", "ecan": can.ECAN})
    CP.dashcamOnly = True
  return CP


def get_car(can_recv: CanRecvCallable, can_send: CanSendCallable, set_obd_multiplexing: ObdCallback, alpha_long_allowed: bool,
            is_release: bool, num_pandas: int = 1, cached_params: CarParamsT | None = None, *, auto_long: bool = False):
  selected_car = Params().get("CarSelected3")
  forced_candidate = get_selected_car_platform(selected_car) if selected_car else None

  # A valid manual selection doesn't need active VIN, ECU presence, or firmware queries.
  # Keep passive CAN fingerprinting since interfaces use it to detect buses and optional equipment.
  candidate, fingerprints, vin, car_fw, source, exact_match = fingerprint(can_recv, can_send, set_obd_multiplexing, num_pandas,
                                                                          cached_params, skip_fw_query=forced_candidate is not None)

  # Another saved vehicle, or one not seen before: load its settings before anything reads them.
  vehicle_settings = StartOfDrive(Params())
  if vehicle_settings.seen(fingerprints, vin, None if forced_candidate is not None else candidate):
    alpha_long_allowed, auto_long = (Params().get_bool(key) for key in ("AlphaLongitudinalEnabled", "SunnyAutoLongitudinal"))
    selected_car = Params().get("CarSelected3")
    previous, forced_candidate = forced_candidate, get_selected_car_platform(selected_car) if selected_car else None
    if previous is not None and forced_candidate is None:
      # The query was skipped for the car that had been selected by hand.
      candidate, fingerprints, vin, car_fw, source, exact_match = fingerprint(can_recv, can_send, set_obd_multiplexing, num_pandas, None)

  if forced_candidate is not None and any(fingerprints.values()) and not harness.is_hkg_traffic(fingerprints):
    carlog.error({"event": "selected car rejected", "selected": str(forced_candidate)})
    forced_candidate = None
    candidate, fingerprints, vin, car_fw, source, exact_match = fingerprint(can_recv, can_send, set_obd_multiplexing, num_pandas,
                                                                            cached_params, skip_fw_query=False)

  if forced_candidate is not None:
    candidate = forced_candidate
    source = CarParams.FingerprintSource.fixed
    exact_match = True

  if candidate is None:
    carlog.error({"event": "car doesn't match any fingerprints", "fingerprints": repr(fingerprints)})
    candidate = "MOCK"

  vehicle_settings.known(str(candidate), vin)
  print(f"SelectedCar = {candidate}")
  Params().put("CarName", str(candidate))

  Params().put("FingerPrints", str(fingerprints))
  CarInterface = interfaces[candidate]
  params = Params()
  auto_long = apply_vehicle_profile(params, get_brand(candidate)) and auto_long
  if source == CarParams.FingerprintSource.fixed and (candidate in MANUAL_ALPHA_CAR or selected_car in MANUAL_ALPHA_NAMES):
    auto_long = False  # the automatic setup declines a car selected by hand, its owner's own switch decides
  # Resolve the current fingerprint and harness before asking for optional longitudinal.
  def get_params() -> CarParams:
    return CarInterface.get_params(candidate, fingerprints, car_fw, alpha_long_allowed and not auto_long, is_release, docs=False)

  CP: CarParams = get_params()
  if candidate in CANFD_CAR:
    CP = check_canfd_harness(CP, get_params, fingerprints, params)
  if auto_long:
    CP.visionPlannerSetup = "native" if CP.openpilotLongitudinalControl else "stock"
  if auto_long and auto_alpha_candidate(CP, recognized=exact_match and source != CarParams.FingerprintSource.fixed,
                                        release=params.get_bool("IsReleaseBranch"),
                                        stock_requested=CP.brand == "hyundai" and params.get_int("HyundaiCameraSCC") == 3):
    unsupported = candidate in (UNSUPPORTED_LONGITUDINAL_CAR | CANFD_UNSUPPORTED_LONGITUDINAL_CAR | CANFD_RADAR_SCC_CAR | CAMERA_SCC_CAR)
    if params.get_bool("OpenpilotEnabledToggle") and not unsupported:
      alpha_cp = CarInterface.get_params(candidate, fingerprints, car_fw, True, is_release, docs=False)
      if alpha_cp.openpilotLongitudinalControl and not alpha_cp.dashcamOnly:
        CP = alpha_cp
        CP.visionPlannerSetup = "alpha"
  CP.carVin = vin
  CP.carFw = car_fw
  CP.fingerprintSource = source
  CP.fuzzyFingerprint = not exact_match

  print("Carrot GitBranch = {}, {}".format(format_git_source(params.get("GitRemote"), params.get("GitBranch")),
                                         params.get("GitCommitDate")))

  return interfaces[CP.carFingerprint](CP)


def get_demo_car_params():
  platform = MOCK.MOCK
  CarInterface = interfaces[platform]
  CP = CarInterface.get_non_essential_params(platform)
  return CP
