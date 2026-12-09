from unittest.mock import Mock

import pytest

from openpilot.system.cdsp_sleep import log_cdsp_sleep, read_cdsp_sleep


def rpmh_block(name, total):
  return f"{name}\n\tVersion:0x1\n\tSleep Count:0x47\n\tSleep Last Entered At:0x36\n\tSleep Last Exited At:0x35\n\tSleep Accumulated Duration:{total}\n"


def test_cdsp_sleep_samples_only_the_named_master(tmp_path, monkeypatch):
  path = tmp_path / "master_stats"
  path.write_text("\n".join((rpmh_block("ADSP", "0x1"), rpmh_block("CDSP", "0x52713137f"), rpmh_block("MPSS", "0x7"))))
  stamps = iter([200, 208])
  monkeypatch.setattr("openpilot.system.cdsp_sleep.time.monotonic_ns", lambda: next(stamps))
  assert read_cdsp_sleep(path) == {"mono_time_ns": 204, "sleep_count": 71, "last_entered_ticks": 54,
                                   "last_exited_ticks": 53, "accumulated_sleep_ticks": 0x52713137f}


@pytest.mark.parametrize("contents", [None, rpmh_block("ADSP", "0"),
                                      rpmh_block("CDSP", "0").replace("Version:0x1", "Version:0x2"),
                                      rpmh_block("CDSP", "-1"), rpmh_block("CDSP", "malformed"),
                                      rpmh_block("CDSP", "0").replace("Sleep Count", "Unknown"),
                                      rpmh_block("CDSP", "0") + " " * 4096])
def test_unavailable_counters_do_not_produce_telemetry(tmp_path, contents):
  path = tmp_path / "master_stats"
  if contents is not None:
    path.write_text(contents)
  assert read_cdsp_sleep(path) is None


def test_log_only_onroad_with_real_counters(monkeypatch):
  params, emit = Mock(), Mock()
  sample = {"accumulated_sleep_ticks": 42, "mono_time_ns": 300}
  read = Mock(side_effect=[None, sample, sample])
  monkeypatch.setattr("openpilot.system.cdsp_sleep.read_cdsp_sleep", read)
  params.get_bool.return_value = False
  log_cdsp_sleep(params, emit)
  read.assert_not_called()
  params.get_bool.assert_called_once_with("IsOnroad")

  params.get_bool.return_value = True
  log_cdsp_sleep(params, emit)
  emit.assert_not_called()
  log_cdsp_sleep(params, emit)
  emit.assert_called_once_with("cdspSleepResidency", **sample)
  emit.side_effect = RuntimeError("diagnostic transport unavailable")
  log_cdsp_sleep(params, emit)
