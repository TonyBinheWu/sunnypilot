from pathlib import Path
import os
import shutil
import subprocess
import sys

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]


def test_build_spinner_uses_only_bootstrap_fonts():
  spinner = (REPO_ROOT / "openpilot/system/ui/spinner.py").read_text(encoding="utf-8")
  assert 'gui_app.init_window("Spinner", font_weights=(FontWeight.NORMAL, FontWeight.PRETENDARD), gpu_only_fonts=True, scale_text=False)' in spinner
  assert "FontWeight.DISPLAY" not in spinner[spinner.index("def main():"):]
  assert "FontWeight.UNIFONT" not in spinner[spinner.index("def main():"):]


@pytest.mark.parametrize(("device", "big", "expected"), [("mici", "0", False), ("tizi", "0", True), ("pc", "1", True)])
def test_manager_can_prepare_ui_without_graphics_or_subscriptions(device, big, expected):
  # The manager imports this entry before forking. Only the hardware and OS
  # scheduling interfaces are stubbed in this fresh interpreter.
  code = '''
import sys
from types import SimpleNamespace
device, expected = sys.argv[1:]
sys.modules["openpilot.system.hardware"] = SimpleNamespace(HARDWARE=SimpleNamespace(get_device_type=lambda: device), TICI=True, PC=False)
sys.modules["openpilot.common.realtime"] = SimpleNamespace(set_core_affinity=None, drop_realtime=None)
sys.modules["openpilot.common.swaglog"] = SimpleNamespace(cloudlog=None)
from openpilot.selfdrive.ui import ui
assert ui.BIG_UI == (expected == "True")
for name in ("pyray", "openpilot.selfdrive.ui.ui_state", "openpilot.selfdrive.ui.layouts.main", "openpilot.selfdrive.ui.mici.layouts.main"):
  assert name not in sys.modules, name
'''
  subprocess.run([sys.executable, "-S", "-c", code, device, str(expected)], cwd=REPO_ROOT, env={**os.environ, "BIG": big},
                 check=True, timeout=10)


def test_continue_script_is_durable_before_installer_waits():
  installer = (REPO_ROOT / "openpilot/selfdrive/ui/installer/installer.cc").read_text(encoding="utf-8")
  write_start = installer.index("// write continue.sh")
  wait_start = installer.index("// wait for the installed software's UI")
  write = installer[write_start:wait_start]

  expected_order = (
    "fwrite(",
    "fflush(",
    "fchmod(",
    "fsync(fileno(of))",
    "fclose(",
    "rename(CONTINUE_NEW_PATH, CONTINUE_PATH)",
    'open("/data", O_RDONLY | O_DIRECTORY)',
    "fsync(data_dir_fd)",
  )
  positions = [write.index(token) for token in expected_order]
  assert positions == sorted(positions)
  assert 'run("mv /data/continue.sh.new' not in write


def test_agnos_ui_failure_uses_independent_recovery_with_its_log(tmp_path):
  git_bash = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/bin/bash.exe"
  bash = str(git_bash) if os.name == "nt" and git_bash.is_file() else shutil.which("bash")
  if bash is None:
    pytest.skip("bash is required")
  source = (REPO_ROOT / "launch_chffrplus.sh").read_text(encoding="utf-8")
  function = source[source.index("function show_agnos_update_failure {"):source.index("function agnos_init {")]
  script = function + r'''
show_startup_failure() {
  printf 'RECOVERY_REASON:%s\nRECOVERY_LOG:%s\n' "$1" "$2"
}
python3() { echo 'Regular UI must not run'; exit 99; }
show_agnos_update_failure 'Missing updater dependency'
'''
  result = subprocess.run([bash, "-c", script], cwd=tmp_path, text=True, capture_output=True, timeout=5)
  assert result.returncode == 0, result.stderr
  assert "RECOVERY_REASON:AGNOS update paused." in result.stdout
  assert "Missing updater dependency" in result.stdout
  assert "RECOVERY_LOG:/data/agnos-updater-ui.log" in result.stdout
  recovery = source[source.index("function show_startup_failure {"):source.index("function launch {")]
  assert '--log "$log_path"' in recovery
