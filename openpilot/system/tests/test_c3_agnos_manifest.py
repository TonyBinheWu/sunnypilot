import ast
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from openpilot.common.basedir import BASEDIR


TICI_DIR = Path(BASEDIR) / "openpilot/system/hardware/tici"


def _load_manifest(name: str) -> list[dict]:
  return json.loads((TICI_DIR / name).read_text(encoding="utf-8"))


def test_c3x_c4_use_upstream_20_8_and_c3_keeps_bluetooth_image() -> None:
  c3 = {partition["name"]: partition for partition in _load_manifest("agnos-tici.json")}
  c4 = {partition["name"]: partition for partition in _load_manifest("agnos.json")}

  assert c3["boot"]["hash_raw"] == "9d1c81ef890edf349e0919260a850ab5d1f95162fbd4b262cfcd52d92c0ac0b8"
  assert c4["boot"]["hash_raw"] == "fcf2f84d9eac25c34262f34abea4415c3d6947f4537b3b7d3f2e2b7e47c785c3"
  assert c3["boot"] != c4["boot"]
  assert c4["system"]["hash_raw"] == "51242fd7fc3802fa56777cc442110a13c671015d6bbd5438bcff7d785c74813f"
  assert all(p["has_ab"] and p["url"].startswith("https://commadist.azureedge.net/agnosupdate/") for p in c4.values())
  assert c4["system"]["sparse"]
  assert c3["system"]["hash_raw"] == "375c5d22335770ac08750660bb5b29a3331c550d6a9875b35f36b88af792ea44"
  assert "agnos-19.8-carrot-bt1" in c3["boot"]["url"]
  assert "agnos-19.8-carrot-bt1" in c3["system"]["url"]
  assert "alt" not in c3["system"]


def test_c3_manifest_preserves_proven_legacy_firmware() -> None:
  c3 = {partition["name"]: partition for partition in _load_manifest("agnos-tici.json")}
  expected_hashes = {
    "xbl": "6710967ca9701f205d7ab19c3a9b0dd2f547e65b3d96048b7c2b03755aafa0f1",
    "xbl_config": "63922cfbfdf4ab87986c4ba8f3a4df5bf28414b3f71a29ec5947336722215535",
    "abl": "32a2174b5f764e95dfc54cf358ba01752943b1b3b90e626149c3da7d5f1830b6",
    "aop": "21370172e590bd4ea907a558bcd6df20dc7a6c7d38b8e62fdde18f4a512ba9e9",
    "devcfg": "d7d7e52963bbedbbf8a7e66847579ca106a0a729ce2cf60f4b8d8ea4b535d620",
  }

  assert {name: c3[name]["hash_raw"] for name in expected_hashes} == expected_hashes


@pytest.mark.parametrize(("model", "version", "manifest"), [
  ("comma tizi", "20.8", "agnos.json"),
  ("comma mici", "20.8", "agnos.json"),
  ("comma tici", "19.8-carrot-bt1", "agnos-tici.json"),
  ("c3", "19.8-carrot-bt1", "agnos-tici.json"),
])
def test_boot_and_background_update_agree(tmp_path, monkeypatch, mocker, model, version, manifest):
  path = tmp_path / "model"
  path.write_bytes(model.encode() + b"\x00")
  monkeypatch.setenv("AGNOS_DEVICE_MODEL_PATH", str(path))
  monkeypatch.setenv("AGNOS_VERSION", "stale")
  monkeypatch.setenv("AGNOS_MANIFEST", "stale")
  monkeypatch.setenv("CARROT_BIG_MODEL_MANIFEST", "unused")

  def run(args, cwd):
    return subprocess.check_output(args, cwd=cwd, text=True)

  selected = run(["bash", "-c", 'source launch_env.sh && echo "$AGNOS_VERSION $AGNOS_MANIFEST"'], BASEDIR)
  assert selected.strip().split() == [version, "openpilot/system/hardware/tici/" + manifest]
  # The previous updater asks the staged branch for the version only.
  assert run(["bash", "-c", "unset AGNOS_VERSION && source launch_env.sh && echo -n $AGNOS_VERSION"], BASEDIR) == version

  # Exercise the production update function without loading hardware or writing partitions.
  updater = Path(BASEDIR) / "openpilot/system/updated/updated.py"
  tree = ast.parse(updater.read_text())
  tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "handle_agnos_update"]
  flash = mocker.Mock()
  monkeypatch.setitem(sys.modules, "openpilot.system.hardware.tici.agnos",
                      SimpleNamespace(get_target_slot_number=lambda: 1, flash_agnos_update=flash))
  hardware = SimpleNamespace(get_device_type=lambda: model.removeprefix("comma "), get_os_version=lambda: "older")
  ns = {"os": os, "HARDWARE": hardware, "cloudlog": mocker.Mock(), "run": run, "set_consistent_flag": mocker.Mock(),
        "set_offroad_alert": mocker.Mock(), "OVERLAY_MERGED": BASEDIR}
  exec(compile(tree, str(updater), "exec"), ns)
  ns["handle_agnos_update"]()
  flash.assert_called_once_with(str(TICI_DIR / manifest), 1, ns["cloudlog"])
  hardware.get_os_version = lambda: version
  ns["handle_agnos_update"]()
  assert flash.call_count == 1


@pytest.mark.parametrize("model", ["comma tizi", "comma mici", "comma tici", "unknown"])
def test_boot_verifies_the_selected_slot_only_when_needed(tmp_path, model):
  (tmp_path / "model").write_text(model)
  env = dict(os.environ, AGNOS_DEVICE_MODEL_PATH=str(tmp_path / "model"), CARROT_BIG_MODEL_MANIFEST="unused",
             AGNOS_UPDATE_CONFIRMATION_FILE=str(tmp_path / "confirmation"))
  source = (Path(BASEDIR) / "launch_chffrplus.sh").read_text()
  init = source[source.index("function agnos_init {"):source.index("function start_carrot_recovery {")]
  harness = """
DIR=$PWD
source launch_env.sh
sudo() { if [ "$1" = reboot ]; then exit 0; fi; }
show_agnos_update_failure() { echo blocked; }
python3() { echo "$2 $3"; }
""" + init.replace("/VERSION", '"$1"') + '\nagnos_init "$1"'
  current = tmp_path / "VERSION"
  current.write_text("19.8-carrot-bt1")

  def boot():
    return subprocess.run(["bash", "-c", harness, "test", str(current)], cwd=BASEDIR, env=env, text=True, capture_output=True, timeout=5)

  result = boot()
  if model == "unknown":
    assert result.returncode != 0 and result.stdout.strip() == "blocked"
  else:
    assert result.returncode == 0
    if model == "comma tici":
      assert not result.stdout
    else:
      assert f"--verify {TICI_DIR}/agnos.json" in result.stdout
      current.write_text("20.8")
      result = boot()
      assert result.returncode == 0 and not result.stdout


@pytest.mark.parametrize("model", [None, b"", b"other"])
def test_unidentified_board_never_selects_an_image(tmp_path, model):
  path = tmp_path / "model"
  if model is not None:
    path.write_bytes(model)
  env = dict(os.environ, AGNOS_DEVICE_MODEL_PATH=str(path), AGNOS_VERSION="stale", AGNOS_MANIFEST="stale")
  result = subprocess.run(["bash", "-c", 'source launch_env.sh && echo "$AGNOS_VERSION $AGNOS_MANIFEST"'],
                          env=env, cwd=BASEDIR, capture_output=True)
  assert result.returncode != 0
  assert not result.stdout
