import pytest

from .replay import replay


def test_local_does_not_create_a_gpu_or_notice():
  result = replay('local')
  assert result['published'] == {'internal': 100} and result['notice'] is result['last_ppt_w'] is None


def test_full_and_derated_runs_stay_current():
  for mode, cap in [('full_load', 90), ('derate', 85)]:
    result = replay(mode)
    assert result['published'] == {'usbGpu': 100} and result['max_publication_gap_ms'] == 50
    assert result['last_ppt_w'] == cap and result['notice'] is None


@pytest.mark.parametrize('fault', ['unplug', 'brownout', 'late', 'drift'])
def test_fault_discards_failed_frame_and_reports_publication_gap(fault):
  result = replay(fault)
  assert result['failed_frame'] == 40 and result['first_local'] == result['notice'] == 41
  assert result['published'] == {'usbGpu': 40, 'internal': 59}
  assert result['max_publication_gap_ms'] == 94


@pytest.mark.parametrize('fault', ['unplug', 'brownout', 'late', 'drift'])
def test_concurrent_experiment_retains_current_source_and_reports_deadline_jitter(fault):
  result = replay(fault, concurrent=True)
  assert result['failed_frame'] == result['first_local'] == result['notice'] == 40
  assert result['published'] == {'usbGpu': 40, 'internal': 60}
  assert result['max_publication_gap_ms'] == (61 if fault == 'late' else 50)


def test_no_stale_cold_or_invalid_standby_can_be_used():
  from dataclasses import replace
  from .standby import Completion, select
  local = Completion(1, 100, 20_000_100)
  for bad in (None, replace(local, frame=2), replace(local, eof_ns=90), replace(local, valid=False),
              replace(local, history_ready=False), replace(local, done_ns=50_000_100), replace(local, done_ns=99)):
    assert select(1, 100, bad, None) is None
  assert select(1, 100, local, replace(local, done_ns=35_000_100)) == ('usbGpu', 35_000_100)
  assert select(1, 100, local, replace(local, done_ns=35_000_101)) == ('internal', 35_000_100)
  assert select(1, 100, local, local, fault_ns=5_000_000) == ('internal', 20_000_100)
