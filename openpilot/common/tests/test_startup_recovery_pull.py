import subprocess

import pytest

from openpilot.common import startup_recovery

DBC = 'opendbc_repo/opendbc/dbc/hyundai_canfd_corner_radar_180_generated.dbc'
FONT = 'openpilot/selfdrive/assets/fonts/Pretendard-Medium.png'


def git(repo, *args):
  return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repos(tmp_path):
  source, device = tmp_path / 'source', tmp_path / 'device'
  source.mkdir()
  git(source, 'init', '-q', '-b', 'carrot-wip')
  for name in (DBC, FONT, 'code.py'):
    (source / name).parent.mkdir(parents=True, exist_ok=True)
    (source / name).write_text('old\n')
  git(source, 'add', '.')
  git(source, 'commit', '-qm', 'old')
  git(tmp_path, 'clone', '-q', str(source), str(device))

  def update():
    for name in (DBC, 'code.py'):
      (source / name).write_text('new\n')
    git(source, 'commit', '-qam', 'new')
  return device, update


def test_files_written_by_the_build_do_not_block_the_update(repos):
  device, update = repos
  for name in (DBC, FONT):
    (device / name).write_text('built\n')
  assert startup_recovery.pull_current_branch(device)[1] is False
  assert (device / DBC).read_text() == 'built\n'  # nothing new, nothing touched
  update()
  assert startup_recovery.pull_current_branch(device)[1] is True
  assert [(device / n).read_text() for n in (DBC, FONT, 'code.py')] == ['new\n', 'old\n', 'new\n']


def test_changes_of_the_user_are_kept_and_named(repos):
  device, update = repos
  (device / DBC).write_text('built\n')
  (device / 'code.py').write_text('mine\n')
  update()
  with pytest.raises(RuntimeError, match='code.py'):
    startup_recovery.pull_current_branch(device)
  assert (device / 'code.py').read_text() == 'mine\n' and (device / DBC).read_text() == 'built\n'
