"""A planner solver that was cut short by a power loss is built again, without the SCons cache."""
import ast
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'SConstruct').is_file())
NAME = 'acados_ocp_solver_pyx'


@pytest.fixture
def bench(tmp_path):
  tree = ast.parse((ROOT / 'openpilot/system/manager/build.py').read_text(encoding='utf-8'))
  body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ('damaged_solvers', 'repair_solvers')
          or isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == 'SOLVER']
  logged = []
  ns = {'Path': Path, 'Spinner': object, 'subprocess': subprocess, 'BASEDIR': str(tmp_path), 'add_file_handler': lambda _: None, 'cloudlog': NS(error=logged.append)}
  exec(compile(ast.Module(body=body, type_ignores=[]), '<build>', 'exec'), ns)
  for place in ('longitudinal_mpc_lib/c_generated_code', 'upstream_mpc/v1_generated_code'):
    folder = tmp_path / 'openpilot/selfdrive/controls/lib' / place
    folder.mkdir(parents=True)
    (folder / f'{NAME}.so').write_bytes(b'\x7fELF PyInit_' + NAME.encode())
    (folder / f'{NAME}.c').write_text('code')
    (folder / f'{NAME}.o').write_text('object')
  commands = tmp_path / 'bin'
  commands.mkdir()

  def scons(script):
    (commands / 'scons').write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$CALLED"\n' + script)
    (commands / 'scons').chmod(0o755)
  env = dict(os.environ, PATH=f'{commands}{os.pathsep}{os.environ["PATH"]}', CALLED=str(tmp_path / 'called'), CARROT_BUILD_TARGETS='x')
  return NS(ns=ns, root=tmp_path, folder=folder, scons=scons, env=env, logged=logged, called=tmp_path / 'called',
            run=lambda: ns['repair_solvers'](NS(update=lambda _: None), env, ['--minimal']))


def test_sound_solvers_are_left_alone(bench):
  bench.scons('exit 1')
  bench.run()
  assert not bench.called.exists() and not bench.logged and (bench.folder / f'{NAME}.c').exists()


@pytest.mark.parametrize('content', [b'', b'\x7fELF without its module'])
def test_a_damaged_one_is_built_from_its_sources(bench, content):
  so = bench.folder / f'{NAME}.so'
  so.write_bytes(content)
  assert bench.ns['damaged_solvers'](bench.root) == [so]
  bench.scons(f'[ -e {bench.folder}/{NAME}.c ] && exit 3\n[ -e {bench.folder}/{NAME}.o ] && exit 4\n[ -n "$CARROT_BUILD_TARGETS" ] && exit 5\nprintf "PyInit_{NAME}" > {so}')
  bench.run()
  assert not bench.logged and not bench.ns['damaged_solvers'](bench.root)
  assert bench.called.read_text().split() == ['-j2', '--cache-disable', '--minimal', str(so.relative_to(bench.root))]


def test_a_failed_repair_is_told_and_does_not_stop_the_start(bench):
  (bench.folder / f'{NAME}.so').write_bytes(b'')
  bench.scons('echo no compiler; exit 2')
  bench.run()
  assert len(bench.logged) == 1 and 'no compiler' in bench.logged[0] and 'v1_generated_code' in bench.logged[0]
