import asyncio
import subprocess
import sys
import types

import pytest

from openpilot.selfdrive.carrot.server.services import auto_update, git_state
from openpilot.common import repo_update


def test_manager_must_be_live_after_any_length_build_and_restart():
  ready = auto_update.ManagerReady(delay=10)
  for now in range(600):
    assert not ready.update(now, False)
  for now in range(600, 610):
    assert not ready.update(now, True)
  assert ready.update(610, True)
  assert not ready.update(611, False)
  assert not ready.update(612, True)
  # A gap in observations cannot count as continuous healthy operation either.
  assert not ready.update(630, True)


def test_manager_monitor_retries_when_messaging_is_not_built_yet(monkeypatch):
  built = False
  clock = 0.0

  def submaster(services):
    if not built:
      raise ImportError("native messaging not built")
    return types.SimpleNamespace(valid={"managerState": True}, alive={"managerState": True}, update=lambda _: None)

  cereal = types.ModuleType("openpilot.cereal")
  cereal.messaging = types.SimpleNamespace(SubMaster=submaster)
  monkeypatch.setitem(sys.modules, "openpilot.cereal", cereal)
  monkeypatch.setattr(auto_update.time, "monotonic", lambda: clock)
  monitor = auto_update.ManagerMonitor()
  assert not monitor.ready()
  built = True
  for tick in range(11):
    clock = float(tick)
    ready = monitor.ready()
  assert ready


@pytest.mark.parametrize("status,expected", [
  ({"available": True, "state": "ok", "behind": 1, "target_head": "new", "head": "old", "branch": "b"}, "new"),
  ({"available": False, "state": "fetch_error", "behind": 1, "target_head": "stale"}, "earlier"),
  ({"available": False, "state": "busy", "behind": 0}, "earlier"),
  ({"available": True, "state": "ok", "behind": 0, "target_head": "old"}, None),
])
def test_download_survives_a_lost_network_and_never_touches_the_checkout(monkeypatch, status, expected):
  async def read():
    return status
  monkeypatch.setattr(auto_update, "get_git_status", read)
  monkeypatch.setattr(auto_update, "_git", lambda *args: pytest.fail("a download must not change the checkout"))
  monitor = types.SimpleNamespace(ready=lambda: True)
  result = asyncio.run(auto_update._download_update(monitor, {"target": "earlier"}))
  assert (result and result["target"]) == expected
  monitor = types.SimpleNamespace(ready=lambda: False)
  assert asyncio.run(auto_update._download_update(monitor, None)) is None


@pytest.fixture
def car(tmp_path, monkeypatch):
  """A real checkout one commit behind, and a vehicle that is switched off."""
  def git(*args, cwd):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()
  server, repo = tmp_path / "server", tmp_path / "repo"
  server.mkdir()
  git("init", "-q", "-b", "main", cwd=server)
  (server / "f").write_text("1")
  git("add", "f", cwd=server)
  git("commit", "-qm", "one", cwd=server)
  git("clone", "-q", str(server), str(repo), cwd=tmp_path)
  old = git("rev-parse", "HEAD", cwd=repo)
  (server / "f").write_text("2")
  git("commit", "-qam", "two", cwd=server)
  git("fetch", "-q", cwd=repo)
  new = git("rev-parse", "origin/main", cwd=repo)
  git("remote", "set-url", "origin", str(tmp_path / "gone"), cwd=repo)  # the phone's hotspot left with the driver
  monkeypatch.setattr(git_state, "CARROT_STATE_DIR", str(tmp_path))
  monkeypatch.setattr(git_state, "CARROT_GIT_STATE_PATH", str(tmp_path / "git.json"))
  monkeypatch.setattr(repo_update, "LOCK_PATH", str(tmp_path / "lock"))
  monkeypatch.setattr(repo_update, "git_process_running", lambda: False)
  monkeypatch.setattr(auto_update, "REPO_DIR", str(repo))
  monkeypatch.setattr(auto_update, "_last_pull_at", float("-inf"))
  monkeypatch.setattr(auto_update, "_set_auto_update_alert", lambda show, detail="": None)

  async def notify(old_head):
    pass
  monkeypatch.setattr(auto_update, "_notify_cwp", notify)
  car = types.SimpleNamespace(old=old, new=new, repo=repo, mode="offroad", off=True, restarts=[], git=lambda *a: git(*a, cwd=repo),
                              download={"branch": "main", "head": old, "target": new})
  monkeypatch.setattr(auto_update, "_running_head", lambda: old)
  monkeypatch.setattr(auto_update, "_auto_reboot_mode", lambda: car.mode)
  monkeypatch.setattr(auto_update, "_request_reboot", lambda: car.restarts.append(car.git("rev-parse", "HEAD")))
  car.apply = lambda download=None: asyncio.run(auto_update._apply_update(types.SimpleNamespace(ready=lambda mode: car.off), download))
  return car


def test_downloaded_update_is_applied_offline_after_the_drive(car):
  assert car.apply(car.download)
  assert car.restarts == [car.new] and (car.repo / "f").read_text() == "2"
  assert git_state.read_auto_update_state()["reboot_requested_head"] == car.new
  assert not car.apply()  # never a restart loop, even if the new version did not come up
  assert car.restarts == [car.new]


def test_nothing_changes_while_the_car_is_on(car):
  car.off = False
  assert not car.apply(car.download)
  assert car.git("rev-parse", "HEAD") == car.old and car.restarts == []


def test_update_without_restart_when_switched_off(car):
  car.mode = "off"
  assert not car.apply(car.download)
  assert car.git("rev-parse", "HEAD") == car.new and car.restarts == []


def test_another_branch_is_left_alone(car):
  car.git("checkout", "-qb", "other")
  assert not car.apply(car.download)
  assert car.git("rev-parse", "HEAD") == car.old and car.restarts == []


def test_manual_pull_is_applied_after_the_drive_but_own_commits_are_not(car):
  car.git("merge", "-q", "--ff-only", car.new)
  assert not car.apply()  # HEAD moved, but no update recorded it
  auto_update.record_manual_update(car.old, car.new)
  assert car.apply() and car.restarts == [car.new]


def test_busy_checkout_is_tried_again_later(car, monkeypatch):
  monkeypatch.setattr(auto_update, "APPLY_LOCK_WAIT", 0.1)
  with repo_update.repo_lock():
    assert not car.apply(car.download)
  assert car.git("rev-parse", "HEAD") == car.old and "error" not in str(git_state.read_auto_update_state())


def test_manual_pull_clears_verified_lock_error_and_preserves_receipt(tmp_path, monkeypatch):
  monkeypatch.setattr(git_state, "CARROT_STATE_DIR", str(tmp_path))
  monkeypatch.setattr(git_state, "CARROT_GIT_STATE_PATH", str(tmp_path / "git.json"))
  alerts = []
  monkeypatch.setattr(auto_update, "_set_auto_update_alert", lambda show: alerts.append(show))
  monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(args, 0))
  git_state.write_auto_update_event("error", error_code="reset_failed", error="index.lock: File exists", reboot_requested_head="receipt")
  auto_update.clear_recovered_git_ref_error()
  assert git_state.read_auto_update_state()["status"] == "idle"
  assert git_state.read_auto_update_state()["reboot_requested_head"] == "receipt"
  assert alerts == [False]


def test_manual_pull_keeps_lock_alert_when_checkout_verification_fails(monkeypatch):
  monkeypatch.setattr(auto_update, "read_auto_update_state", lambda: {
    "status": "error", "error_code": "reset_failed", "error": "index.lock: File exists",
  })
  monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(args, 1))
  monkeypatch.setattr(auto_update, "write_auto_update_event", lambda *args, **kwargs: pytest.fail("must preserve alert"))
  auto_update.clear_recovered_git_ref_error()


def test_failed_fetch_never_uses_stale_behind_count():
  assert auto_update._verified_update_target({
    "available": False,
    "state": "fetch_error",
    "behind": 3,
    "target_head": "stale-head",
  }) == (0, "")
  assert auto_update._verified_update_target({
    "available": True,
    "state": "ok",
    "behind": 3,
    "target_head": "verified-head",
  }) == (3, "verified-head")


def test_git_pull_reports_success_without_arming_reboot_when_nothing_changed(monkeypatch):
  responses = iter([
    (0, "old-head"),
    (0, "HEAD is now at old-head"),
    (0, "Already up to date."),
    (0, "old-head"),
    (0, "old-head"),
  ])
  errors = []

  async def fake_git(args, timeout):
    del args, timeout
    return next(responses)

  monkeypatch.setattr(auto_update, "_git", fake_git)
  monkeypatch.setattr(auto_update, "read_auto_update_state", dict)
  monkeypatch.setattr(auto_update, "write_auto_update_event", lambda status, **fields: {"status": status, **fields})
  monkeypatch.setattr(auto_update, "_record_error", lambda code, detail, **fields: errors.append((code, detail, fields)))

  assert asyncio.run(auto_update._run_git_pull("old-head")) == (True, False, "old-head")
  assert errors[0][0] == "head_unchanged"


def test_git_pull_reports_actual_update_and_records_pull_time(monkeypatch):
  responses = iter([
    (0, "old-head"),
    (0, "HEAD is now at old-head"),
    (0, "Updating old-head..new-head\nFast-forward\n 2 files changed"),
    (0, "new-head"),
    (0, "new-head"),
  ])
  recorded = []
  commands = []

  async def fake_git(args, timeout):
    commands.append(args)
    return next(responses)

  async def fake_notify(old_head):
    recorded.append(("notify", old_head))

  monkeypatch.setattr(auto_update, "_git", fake_git)
  monkeypatch.setattr(auto_update, "read_auto_update_state", dict)
  monkeypatch.setattr(auto_update, "write_auto_update_event", lambda status, **fields: {"status": status, **fields})
  monkeypatch.setattr(auto_update, "_set_auto_update_alert", lambda show, detail="": recorded.append(("alert", show)))
  monkeypatch.setattr(auto_update, "write_git_pull_time", lambda: recorded.append(("time", None)))
  monkeypatch.setattr(auto_update, "_notify_cwp", fake_notify)

  assert asyncio.run(auto_update._run_git_pull("new-head")) == (True, True, "new-head")
  assert recorded == [("alert", False), ("time", None), ("notify", "old-head")]
  assert ["merge", "--ff-only", "new-head"] in commands
  assert not any(args[0] == "pull" for args in commands)


def test_git_pull_failure_is_persisted_and_never_reports_update(monkeypatch):
  responses = iter([
    (0, "old-head"),
    (0, "HEAD is now at old-head"),
    (1, "fatal: unable to access remote"),
  ])
  errors = []

  async def fake_git(args, timeout):
    del args, timeout
    return next(responses)

  monkeypatch.setattr(auto_update, "_git", fake_git)
  monkeypatch.setattr(auto_update, "read_auto_update_state", dict)
  monkeypatch.setattr(auto_update, "write_auto_update_event", lambda status, **fields: {"status": status, **fields})
  monkeypatch.setattr(auto_update, "_record_error", lambda code, detail, **fields: errors.append((code, detail, fields)))

  assert asyncio.run(auto_update._run_git_pull("new-head")) == (False, False, "")
  assert errors[0][0:2] == ("pull_failed", "fatal: unable to access remote")
  assert errors[0][2]["old_head"] == "old-head"
  assert errors[0][2]["target_head"] == "new-head"
  assert errors[0][2]["reset_rc"] == 0
  assert errors[0][2]["pull_rc"] == 1


def test_git_pull_does_not_modify_repo_when_attempt_cannot_be_persisted(monkeypatch):
  calls = []
  errors = []

  async def fake_git(args, timeout):
    del timeout
    calls.append(args)
    return 0, "old-head"

  monkeypatch.setattr(auto_update, "_git", fake_git)
  monkeypatch.setattr(auto_update, "read_auto_update_state", dict)
  monkeypatch.setattr(auto_update, "write_auto_update_event", lambda status, **fields: {})
  monkeypatch.setattr(auto_update, "_record_error", lambda code, detail, **fields: errors.append((code, detail, fields)))

  assert asyncio.run(auto_update._run_git_pull("new-head")) == (False, False, "")
  assert calls == [["rev-parse", "HEAD"]]
  assert errors[0][0] == "state_write_failed"


def test_same_target_that_already_requested_reboot_is_blocked_before_git_pull(monkeypatch):
  errors = []

  async def fail_git(args, timeout):
    raise AssertionError(f"git should not run: {args} {timeout}")

  monkeypatch.setattr(auto_update, "_git", fail_git)
  monkeypatch.setattr(auto_update, "read_auto_update_state", lambda: {
    "status": "reboot_requested",
    "reboot_requested_head": "same-head",
  })
  monkeypatch.setattr(auto_update, "_record_error", lambda code, detail, **fields: errors.append((code, detail, fields)))

  assert asyncio.run(auto_update._run_git_pull("same-head")) == (False, False, "")
  assert errors[0][0] == "duplicate_reboot_blocked"
  assert errors[0][2]["blocked"] is True


def test_git_pull_requires_new_head_to_match_upstream(monkeypatch):
  responses = iter([
    (0, "old-head"),
    (0, "HEAD is now at old-head"),
    (0, "Updating old-head..unexpected-head\nFast-forward"),
    (0, "unexpected-head"),
    (0, "expected-head"),
  ])
  errors = []

  async def fake_git(args, timeout):
    del args, timeout
    return next(responses)

  monkeypatch.setattr(auto_update, "_git", fake_git)
  monkeypatch.setattr(auto_update, "read_auto_update_state", dict)
  monkeypatch.setattr(auto_update, "write_auto_update_event", lambda status, **fields: {"status": status, **fields})
  monkeypatch.setattr(auto_update, "_record_error", lambda code, detail, **fields: errors.append((code, detail, fields)))

  assert asyncio.run(auto_update._run_git_pull("expected-head")) == (True, False, "unexpected-head")
  assert errors[0][0] == "head_mismatch"


def test_auto_update_state_survives_as_bounded_history(tmp_path, monkeypatch):
  state_path = tmp_path / "git.json"
  monkeypatch.setattr(git_state, "CARROT_STATE_DIR", str(tmp_path))
  monkeypatch.setattr(git_state, "CARROT_GIT_STATE_PATH", str(state_path))

  requested = git_state.write_auto_update_event(
    "reboot_requested",
    target_head="target-head",
    reboot_requested_head="target-head",
  )
  assert requested["reboot_requested_head"] == "target-head"

  for index in range(git_state.AUTO_UPDATE_HISTORY_LIMIT + 3):
    assert git_state.write_auto_update_event("error", error_code=f"error-{index}")

  data = git_state.read_git_state()
  assert data["auto_update"]["reboot_requested_head"] == "target-head"
  assert data["auto_update"]["error_code"] == f"error-{git_state.AUTO_UPDATE_HISTORY_LIMIT + 2}"
  assert len(data["auto_update_history"]) == git_state.AUTO_UPDATE_HISTORY_LIMIT


@pytest.mark.parametrize("error", [
  "fatal: couldn't find remote ref refs/heads/release-tizi-staging",
  "fatal: Cannot fast-forward to multiple branches.",
])
def test_manual_pull_recovery_clears_ref_error_but_preserves_reboot_receipt(tmp_path, monkeypatch, error):
  monkeypatch.setattr(git_state, "CARROT_STATE_DIR", str(tmp_path))
  monkeypatch.setattr(git_state, "CARROT_GIT_STATE_PATH", str(tmp_path / "git.json"))
  alerts = []
  monkeypatch.setattr(auto_update, "_set_auto_update_alert", lambda show: alerts.append(show))
  git_state.write_auto_update_event(
    "error", error_code="pull_failed", error=error,
    reboot_requested_head="already-requested",
  )

  auto_update.clear_recovered_git_ref_error()

  state = git_state.read_auto_update_state()
  assert state["status"] == "idle"
  assert state["error"] == ""
  assert state["reboot_requested_head"] == "already-requested"
  assert alerts == [False]
  assert git_state.read_git_state()["auto_update_history"][0]["error_code"] == "pull_failed"


def test_manual_pull_does_not_clear_unrelated_or_reboot_errors(monkeypatch):
  def unexpected(*args, **kwargs):
    raise AssertionError("unrelated failure must remain visible")

  monkeypatch.setattr(auto_update, "write_auto_update_event", unexpected)
  monkeypatch.setattr(auto_update, "_set_auto_update_alert", unexpected)
  for state in [
    {"status": "error", "error_code": "head_mismatch", "error": "incorrect HEAD"},
    {"status": "reboot_blocked", "error_code": "duplicate_reboot_blocked"},
    {"status": "error", "error_code": "pull_failed", "error": "connection failed"},
  ]:
    monkeypatch.setattr(auto_update, "read_auto_update_state", lambda state=state: state)
    auto_update.clear_recovered_git_ref_error()
