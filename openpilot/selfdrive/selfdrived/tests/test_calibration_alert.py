"""Calibration needs the driving model: without it the screen must not ask for more speed."""
from types import SimpleNamespace as NS

import pytest

from openpilot.cereal import log
from openpilot.selfdrive.selfdrived import events


class Messages(dict):
  def __init__(self, seconds, model):
    super().__init__(liveCalibration=NS(calStatus=log.LiveCalibrationData.Status.uncalibrated, calPerc=0))
    self.frame, self.seen = int(seconds * 100), {'modelV2': model}


@pytest.mark.parametrize('seconds,model,stopped', [(10, False, False), (events.MODEL_START_TIME - 1, False, False),
                                                   (events.MODEL_START_TIME + 1, False, True), (600, True, False)])
def test_the_screen_names_the_missing_model(monkeypatch, seconds, model, stopped):
  monkeypatch.setattr(events, 'tr', lambda text: text)
  alert = events.calibration_incomplete_alert(None, None, Messages(seconds, model), True, 0, None)
  assert (alert.alert_text_1 == 'Driving Model Not Running') == stopped
  assert ('Calibrating' in alert.alert_text_1) != stopped
