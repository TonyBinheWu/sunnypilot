from __future__ import annotations

import asyncio
import os
import re
import subprocess
import time

from openpilot.common.async_process import prepare_repo, run_process, wait_repo_lock
from openpilot.common.repo_update import RepoBusyError
from openpilot.common.restart_guard import SERVICES, ignition_off, mark_update_restart, restart_reason
from .git_state import read_auto_update_state, write_auto_update_event, write_git_pull_time
from .git_status import REPO_DIR, clear_git_status_cache, get_git_status
from .web_settings import read_web_settings

# Device-side auto update. Runs inside carrot_server (always_run), so it works
# whenever the device is on, with no browser open. New commits are downloaded
# while the car is in use. They are written to the checkout, followed by a restart,
# only after the car has been switched off, so a drive never mixes two versions.
AUTO_UPDATE_POLL_INTERVAL = 60.0
AUTO_UPDATE_COOLDOWN = 300.0       # min seconds between pulls
AUTO_UPDATE_INITIAL_DELAY = 0.0
AUTO_UPDATE_READY_DELAY = 10.0
APPLY_DELAY = 5.0                  # the car has to stay off (or in P) this long
APPLY_RETRY = 10.0
APPLY_LOCK_WAIT = 30.0
RESET_TIMEOUT = 120.0
PULL_TIMEOUT = 180.0
GIT_INFO_TIMEOUT = 10.0    # cheap rev-parse/log/diff lookups
NOTIFY_TIMEOUT = 4.0       # CWP push POST (fire-and-forget)
AUTO_UPDATE_ERROR_ALERT = "Offroad_CarrotAutoUpdateFailed"
AUTO_UPDATE_ERROR_DETAIL_LIMIT = 2000

AUTO_REBOOT_OFF = "off"
AUTO_REBOOT_PARK = "park"
AUTO_REBOOT_OFFROAD = "offroad"
AUTO_REBOOT_MODES = {AUTO_REBOOT_OFF, AUTO_REBOOT_PARK, AUTO_REBOOT_OFFROAD}

_last_pull_at = float("-inf")


async def _git(args: list[str], timeout: float) -> tuple[int, str]:
  try:
    return await run_process(["git", *args], cwd=REPO_DIR, timeout=timeout)
  except asyncio.TimeoutError:
    return 124, "timeout"
  except Exception as exc:
    return 1, str(exc)


def _auto_update_enabled() -> bool:
  try:
    return bool(read_web_settings().get("auto_update_git_pull"))
  except Exception:
    return False


def _auto_reboot_mode() -> str:
  try:
    mode = str(read_web_settings().get("auto_update_reboot") or AUTO_REBOOT_OFF).strip().lower()
  except Exception:
    return AUTO_REBOOT_OFF
  return mode if mode in AUTO_REBOOT_MODES else AUTO_REBOOT_OFF


def _verified_update_target(status: dict) -> tuple[int, str]:
  # A failed fetch can leave a stale remote-tracking ref that still reports
  # `behind > 0`. Never use that stale count to start an automatic pull.
  if not bool(status.get("available")) or status.get("state") != "ok":
    return 0, ""
  behind = max(0, int(status.get("behind") or 0))
  target_head = str(status.get("target_head") or "").strip()
  return (behind, target_head) if behind > 0 and target_head else (0, "")


def _message_valid(sm, service: str) -> bool:
  try:
    return bool(sm.valid[service]) and bool(sm.alive[service])
  except Exception:
    return False


class VehicleWatch:
  """The car has been off, or on request standing in P, without a break for APPLY_DELAY."""

  def __init__(self):
    self.sm = None
    self.condition = ManagerReady(APPLY_DELAY)

  def ready(self, mode: str) -> bool:
    try:
      if self.sm is None:
        from openpilot.cereal import messaging
        self.sm = messaging.SubMaster(list(SERVICES))
      self.sm.update(0)
      now = time.monotonic()
      valid = ignition_off(self.sm, now) or (mode == AUTO_REBOOT_PARK and _message_valid(self.sm, "deviceState") and not restart_reason(self.sm, now))
    except Exception:
      self.sm = None
      valid = False
    return self.condition.update(time.monotonic(), valid)


def _running_head() -> str:
  from openpilot.common.params import Params

  return str(Params().get("GitCommit") or "").strip()


def _request_reboot() -> None:
  from openpilot.common.params import Params

  mark_update_restart()
  Params().put_bool("DoReboot", True)


def _short_error(output: str, fallback: str) -> str:
  detail = " ".join(str(output or "").strip().split())
  return (detail or fallback)[-AUTO_UPDATE_ERROR_DETAIL_LIMIT:]


def _set_auto_update_alert(show: bool, detail: str = "") -> None:
  try:
    from openpilot.selfdrive.selfdrived.alertmanager import set_offroad_alert

    set_offroad_alert(AUTO_UPDATE_ERROR_ALERT, show, extra_text=detail if show else None)
  except Exception as exc:
    print(f"[auto_update] offroad alert error: {exc}", flush=True)


def _record_error(error_code: str, detail: str, *, blocked: bool = False, **fields) -> None:
  error = _short_error(detail, error_code)
  status = "reboot_blocked" if blocked else "error"
  write_auto_update_event(status, error_code=error_code, error=error, **fields)
  _set_auto_update_alert(True, error)
  print(f"[auto_update] {status} code={error_code}: {error}", flush=True)


def record_manual_update(old_head: str, new_head: str) -> None:
  """A git pull by hand is applied after the drive in the same way as an automatic one."""
  if new_head and new_head != old_head:
    write_auto_update_event("updated", old_head=old_head, new_head=new_head, target_head=new_head, error_code="", error="")
    _set_auto_update_alert(False)


def clear_recovered_git_ref_error() -> None:
  """Called after a successful manual pull; keep reboot receipts intact."""
  state = read_auto_update_state()
  error = str(state.get("error") or "")
  ref_error = state.get("error_code") == "pull_failed" and "couldn't find remote ref" in error
  multiple_error = state.get("error_code") == "pull_failed" and "Cannot fast-forward to multiple branches" in error
  lock_error = state.get("error_code") in {"reset_failed", "pull_failed", "git_busy"} and "index.lock" in error and "File exists" in error
  if lock_error:
    # A successful pull alone can leave local modifications in the legacy API.
    # Clear the old alert only after verifying both a valid HEAD and its files.
    for args in (["rev-parse", "--verify", "HEAD^{commit}"], ["--no-optional-locks", "diff", "--quiet", "HEAD", "--"]):
      result = subprocess.run(["git", *args], cwd=REPO_DIR, capture_output=True, timeout=GIT_INFO_TIMEOUT)
      if result.returncode:
        return
  if state.get("status") in {"error", "waiting"} and (ref_error or lock_error or multiple_error):
    if write_auto_update_event("idle", error_code="", error=""):
      _set_auto_update_alert(False)


class ManagerReady:
  """A live manager heartbeat, not elapsed boot time or a persistent flag."""

  def __init__(self, delay: float = AUTO_UPDATE_READY_DELAY):
    self.delay = delay
    self.ready_since: float | None = None
    self.last_sample: float | None = None

  def update(self, now: float, valid: bool) -> bool:
    if self.last_sample is not None and now - self.last_sample > 2.5:
      self.ready_since = None
    self.last_sample = now
    if not valid:
      self.ready_since = None
      return False
    if self.ready_since is None:
      self.ready_since = now
    return now - self.ready_since >= self.delay


class ManagerMonitor:
  def __init__(self):
    self.sm = None
    self.condition = ManagerReady()

  def ready(self) -> bool:
    # The external web server can start before native messaging has been built.
    # A failed early import must not permanently kill the automatic-update task.
    try:
      if self.sm is None:
        from openpilot.cereal import messaging
        self.sm = messaging.SubMaster(["managerState"])
      self.sm.update(0)
      valid = _message_valid(self.sm, "managerState")
    except Exception:
      self.sm = None
      valid = False
    return self.condition.update(time.monotonic(), valid)

  async def observe(self) -> None:
    # Keep observing while fetch/pull awaits network I/O, so a manager restart
    # cannot be hidden by a long update-status request.
    while True:
      self.ready()
      await asyncio.sleep(1.0)


async def _download_update(monitor, download: dict | None) -> dict | None:
  """The update waiting to be applied. Checking for updates already fetches its commits, which is safe while driving."""
  if not monitor.ready():
    return download
  status = await get_git_status()
  if status.get("state") != "ok":
    return download  # offline or busy: what was downloaded earlier stays usable
  behind, target_head = _verified_update_target(status)
  if not behind:
    return None
  if not download or download["target"] != target_head:
    print(f"[auto_update] downloaded {target_head[:12]}, applied after the drive", flush=True)
  return {"branch": status.get("branch"), "head": status.get("head"), "target": target_head}


async def _apply_update(vehicle, download: dict | None) -> bool:
  """With the car off: write the downloaded version and restart. Needs no network. True when a restart was requested."""
  global _last_pull_at
  try:
    async with wait_repo_lock(APPLY_LOCK_WAIT):
      await prepare_repo(REPO_DIR)
      rc, head = await _git(["rev-parse", "HEAD"], GIT_INFO_TIMEOUT)
      if rc or not vehicle.ready(_auto_reboot_mode()):
        return False
      if download and download["head"] == head and time.monotonic() - _last_pull_at >= AUTO_UPDATE_COOLDOWN:
        # A manual checkout may have changed the branch since the download.
        rc, branch = await _git(["branch", "--show-current"], GIT_INFO_TIMEOUT)
        if rc or branch != download["branch"]:
          return False
        _last_pull_at = time.monotonic()
        _, updated, new_head = await _run_git_pull(download["target"])
        if not updated:
          return False
        head = new_head
      mode = _auto_reboot_mode()
      state = read_auto_update_state()
      # Only what an update brought is applied this way, not a commit or checkout made by hand.
      if mode == AUTO_REBOOT_OFF or state.get("status") != "updated" or state.get("new_head") != head or _running_head() == head:
        return False
      # The driver may be back already. The restart then waits for the next stop.
      if not vehicle.ready(mode):
        return False
      return _restart_into(head, mode)
  except RepoBusyError as exc:
    # Contention is a retry condition, not an update failure/offroad alert.
    if read_auto_update_state().get("status") == "pulling":
      write_auto_update_event("waiting", error_code="git_busy", error=str(exc))
    print(f"[auto_update] waiting: {exc}", flush=True)
    return False
  finally:
    clear_git_status_cache()


def _restart_into(head: str, mode: str) -> bool:
  if read_auto_update_state().get("reboot_requested_head") == head:
    _record_error(
      "duplicate_reboot_blocked",
      f"Automatic reboot for {head[:12]} was already requested",
      blocked=True, new_head=head, target_head=head, reboot_requested_head=head, reboot_mode=mode,
    )
    return False
  if not write_auto_update_event("reboot_requested", new_head=head, target_head=head, error_code="", error="",
                                 reboot_requested_head=head, reboot_mode=mode):
    _record_error("state_write_failed", "Unable to save automatic-update reboot request")
    return False
  print(f"[auto_update] restarting into {head[:12]} mode={mode}", flush=True)
  _request_reboot()
  return True


async def _diff_stats(old_head: str, new_head: str) -> tuple[int, int, int]:
  # Aggregate "N files changed, X insertions(+), Y deletions(-)" across the pull.
  _, out = await _git(["diff", "--shortstat", old_head, new_head], GIT_INFO_TIMEOUT)
  files = additions = deletions = 0
  m = re.search(r"(\d+) files? changed", out)
  if m:
    files = int(m.group(1))
  m = re.search(r"(\d+) insertions?\(\+\)", out)
  if m:
    additions = int(m.group(1))
  m = re.search(r"(\d+) deletions?\(-\)", out)
  if m:
    deletions = int(m.group(1))
  return files, additions, deletions


async def _notify_cwp(old_head: str) -> None:
  # Best-effort "what changed" push to the CWP NAS, reusing the cweb_push client
  # helpers. Never raises (caller wraps too) and runs the blocking POST in a
  # thread so the aiohttp event loop is never stalled by a dead/slow server.
  from openpilot.common.params import Params

  from ...cweb_push import (
    _decode_default_report_url,
    _default_notify_url,
    device_id,
    post_json,
  )

  if not old_head:
    return

  rc, new_head = await _git(["rev-parse", "HEAD"], GIT_INFO_TIMEOUT)
  new_head = new_head.strip()
  if rc != 0 or not new_head or new_head == old_head:
    return

  _, branch = await _git(["branch", "--show-current"], GIT_INFO_TIMEOUT)
  branch = branch.strip()

  rc, log_out = await _git(["log", "--pretty=%h|%s", f"{old_head}..{new_head}"], GIT_INFO_TIMEOUT)
  commits = []
  if rc == 0:
    for line in log_out.splitlines():
      h, sep, subject = line.partition("|")
      if sep:
        commits.append({"hash": h.strip(), "subject": subject.strip()})
  if not commits:
    return

  files, additions, deletions = await _diff_stats(old_head, new_head)

  report_url = os.environ.get("CWEB_PUSH_REPORT_URL") or _decode_default_report_url()
  notify_url = os.environ.get("CWEB_PUSH_NOTIFY_URL") or _default_notify_url(report_url)

  payload = {
    "deviceId": device_id(Params()),
    "branch": branch,
    "count": len(commits),
    "head": new_head[:7],
    "commits": commits[:10],
    "files": files,
    "additions": additions,
    "deletions": deletions,
  }
  token = (os.environ.get("CWEB_PUSH_REPORT_TOKEN") or "").strip()
  if token:
    payload["token"] = token

  ok, status, _ = await asyncio.to_thread(post_json, notify_url, payload, NOTIFY_TIMEOUT)
  print(f"[auto_update] notify {'sent' if ok else 'failed'} commits={len(commits)} http={status}", flush=True)


async def _run_git_pull(target_head: str) -> tuple[bool, bool, str]:
  if not target_head:
    _record_error("upstream_read_failed", "No verified update target")
    return False, False, ""
  previous = read_auto_update_state()
  if target_head and previous.get("reboot_requested_head") == target_head:
    if previous.get("status") != "reboot_blocked" or previous.get("target_head") != target_head:
      _record_error(
        "duplicate_reboot_blocked",
        f"Automatic reboot for {target_head[:12]} was already requested",
        blocked=True,
        target_head=target_head,
        reboot_requested_head=target_head,
      )
    return False, False, ""

  rc, old_head = await _git(["rev-parse", "HEAD"], GIT_INFO_TIMEOUT)
  old_head = old_head.strip() if rc == 0 else ""
  if not old_head:
    _record_error("head_read_failed", "Unable to read the current Git HEAD", target_head=target_head)
    return False, False, ""

  attempted_at = int(time.time())
  started = write_auto_update_event(
    "pulling",
    attempted_at=attempted_at,
    old_head=old_head,
    new_head="",
    target_head=target_head,
    reset_rc=None,
    pull_rc=None,
    error_code="",
    error="",
  )
  if not started:
    _record_error("state_write_failed", "Unable to save automatic-update attempt")
    return False, False, ""

  # Keep the existing hard-reset behavior, but never pull or reboot if it fails.
  reset_rc, reset_out = await _git(["reset", "--hard"], RESET_TIMEOUT)
  if reset_rc != 0:
    if "index.lock" in reset_out and "File exists" in reset_out:
      raise RepoBusyError(reset_out)
    _record_error(
      "reset_failed",
      reset_out,
      attempted_at=attempted_at,
      old_head=old_head,
      target_head=target_head,
      reset_rc=reset_rc,
    )
    return False, False, ""

  # Apply only the selected branch's pinned commit. FETCH_HEAD can be rewritten
  # by another fetch and must never determine which branches get merged.
  pull_rc, pull_out = await _git(["merge", "--ff-only", target_head], PULL_TIMEOUT)
  if pull_rc != 0:
    if "index.lock" in pull_out and "File exists" in pull_out:
      raise RepoBusyError(pull_out)
    _record_error(
      "pull_failed",
      pull_out,
      attempted_at=attempted_at,
      old_head=old_head,
      target_head=target_head,
      reset_rc=reset_rc,
      pull_rc=pull_rc,
    )
    return False, False, ""

  head_rc, new_head = await _git(["rev-parse", "HEAD"], GIT_INFO_TIMEOUT)
  new_head = new_head.strip() if head_rc == 0 else ""
  common_fields = {
    "attempted_at": attempted_at,
    "old_head": old_head,
    "new_head": new_head,
    "target_head": target_head,
    "reset_rc": reset_rc,
    "pull_rc": pull_rc,
  }
  if not new_head:
    _record_error("head_read_failed", "Unable to verify Git HEAD after pull", **common_fields)
    return False, False, ""
  if new_head == old_head:
    _record_error("head_unchanged", "git pull completed but HEAD did not change", **common_fields)
    return True, False, new_head
  if new_head != target_head:
    _record_error(
      "head_mismatch",
      f"Pulled HEAD {new_head[:12]} does not match selected target {target_head[:12]}",
      **common_fields,
    )
    return True, False, new_head

  if previous.get("reboot_requested_head") == new_head:
    write_git_pull_time()
    _record_error(
      "duplicate_reboot_blocked",
      f"Automatic reboot for {new_head[:12]} was already requested",
      blocked=True,
      reboot_requested_head=new_head,
      **common_fields,
    )
    return True, False, new_head

  updated = write_auto_update_event(
    "updated",
    error_code="",
    error="",
    **common_fields,
  )
  if not updated:
    _record_error("state_write_failed", "Unable to save the verified automatic update", **common_fields)
    return True, False, new_head

  _set_auto_update_alert(False)
  try:
    write_git_pull_time()
  except Exception:
    pass
  try:
    await _notify_cwp(old_head)
  except Exception as exc:
    print(f"[auto_update] notify skipped: {exc}", flush=True)
  return True, True, new_head


async def auto_update_loop(
  interval: float = AUTO_UPDATE_POLL_INTERVAL,
  initial_delay: float = AUTO_UPDATE_INITIAL_DELAY,
) -> None:
  monitor, pending = ManagerMonitor(), {"download": None}
  async with asyncio.TaskGroup() as group:
    group.create_task(monitor.observe())
    group.create_task(_apply_loop(VehicleWatch(), pending))
    await _download_loop(monitor, pending, interval, initial_delay)


async def _download_loop(monitor, pending: dict, interval: float, initial_delay: float) -> None:
  next_check = 0.0
  if initial_delay > 0:
    await asyncio.sleep(initial_delay)

  while True:
    try:
      if not _auto_update_enabled():
        pending["download"] = None
      elif monitor.ready() and time.monotonic() >= next_check:
        pending["download"] = await _download_update(monitor, pending["download"])
        next_check = time.monotonic() + interval
    except asyncio.CancelledError:
      raise
    except Exception as exc:
      print(f"[auto_update] loop error: {exc}", flush=True)
    await asyncio.sleep(1.0)


async def _apply_loop(vehicle, pending: dict) -> None:
  # Separate from the download: a check that hangs on a lost network must not delay the work after the drive.
  next_try = 0.0
  while True:
    try:
      if vehicle.ready(_auto_reboot_mode()) and time.monotonic() >= next_try:
        if pending["download"] or read_auto_update_state().get("status") == "updated":
          if await _apply_update(vehicle, pending["download"]):
            return
        next_try = time.monotonic() + APPLY_RETRY
    except asyncio.CancelledError:
      raise
    except Exception as exc:
      _record_error("apply_failed", str(exc))
      next_try = time.monotonic() + AUTO_UPDATE_COOLDOWN
    await asyncio.sleep(1.0)
