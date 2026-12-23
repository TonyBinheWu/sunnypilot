from types import SimpleNamespace

import pytest

from opendbc.car.hyundai.values import HyundaiFlags
from openpilot.cereal import log
from openpilot.selfdrive.selfdrived.events import ET, EVENTS

EventName = log.OnroadEvent.EventName


@pytest.mark.parametrize("brand,dashcam,flags,expected", [
  ("hyundai", True, HyundaiFlags.CANFD, "Harness not recognized"),
  ("hyundai", False, HyundaiFlags.CANFD, "Dashcam Mode"),  # openpilot was switched off
  ("hyundai", True, HyundaiFlags.LEGACY, "Dashcam Mode"),
  ("tesla", True, HyundaiFlags.CANFD, "Dashcam Mode"),
])
def test_only_a_harness_mismatch_asks_to_check_the_harness(brand, dashcam, flags, expected):
  cp = SimpleNamespace(brand=brand, dashcamOnly=dashcam, flags=int(flags))
  alert = EVENTS[EventName.dashcamMode][ET.PERMANENT](cp, None, None, True, 0, None)
  assert alert.alert_text_1 == expected
