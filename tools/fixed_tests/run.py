#!/usr/bin/env python3
"""The same recorded stretches for two versions: is the new one better?

Usage: python tools/fixed_tests/run.py --old <tree> --new <tree> [--folder .analysis/fixed_tests] [--only words of a name]
Both trees need their compiled parts. --folder has questions.json and the recordings, see README.md. They hold places and stay on this computer.
Ends with 1 when something got worse.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import html
import json
import os
from pathlib import Path
import subprocess
import sys

CHECKS = Path(__file__).with_name('checks.py')
WAIT = 170  # s
WORDS = {'better': '變好', 'worse': '變差', 'same': '沒變', 'new': '新增', 'unknown': '無法比較', 'fine': '可接受'}


def judge(question, old, new):
  """(result, old text, new text). Lower values are better, up to 'fine' a small loss is accepted and
  above 'most' it is always bad. 'expect': 'same' compares the whole output."""
  unit, a, b = question.get('unit', ''), old.get('value'), new.get('value')

  def text(value):
    return '—' if value is None else f'{value:.{question.get("digits", 1)}f}{unit}'
  if question.get('expect') == 'same':
    x, y = old.get('series'), new.get('series')
    if not x or not y or len(x) != len(y):
      return 'unknown', '—', '—'
    apart = max(abs(p - q) for p, q in zip(x, y, strict=True))
    return ('same' if apart <= question.get('tolerance', .001) else 'worse'), '—', f'最多差 {apart:.3f}'
  if b is None:
    return 'unknown', text(a), text(b)
  if a is None:
    return ('worse' if b > question.get('most', float('inf')) else 'new'), text(a), text(b)
  tolerance = max(question.get('tolerance', 0.), .02 * abs(a))
  result = 'same' if abs(b - a) <= tolerance else 'better' if b < a else 'fine' if b <= question.get('fine', -1.) else 'worse'
  return ('worse' if b > question.get('most', float('inf')) else result), text(a), text(b)


def ask(tree, question, folder, number):
  tree = Path(tree).resolve()
  prefix = f'fixed{os.getpid()}_{number}'
  environment = {**os.environ, 'PYTHONPATH': os.pathsep.join((str(tree), str(tree / 'opendbc_repo'))), 'OPENPILOT_PREFIX': prefix,
                 'OPENBLAS_NUM_THREADS': '1'}
  queues = Path('/dev/shm') / f'msgq_{prefix}'
  if queues.parent.is_dir():
    queues.mkdir(exist_ok=True)
  try:
    done = subprocess.run([sys.executable, str(CHECKS), json.dumps(question), str(folder)], cwd=tree, env=environment,
                          capture_output=True, text=True, timeout=WAIT)
    line = next((row for row in reversed(done.stdout.splitlines()) if row.startswith('ANSWER ')), None)
    return json.loads(line[7:]) if line else {'value': None, 'error': (done.stderr or 'no answer')[-300:]}
  except subprocess.TimeoutExpired:
    return {'value': None, 'error': 'took too long'}
  finally:
    if queues.is_dir():
      for file in queues.iterdir():
        file.unlink()
      queues.rmdir()


def page(rows):
  color = {'better': '#07704f', 'worse': '#a85f00'}
  cells = ''.join('<tr>' + ''.join(f'<td>{html.escape(str(v))}</td>' for v in (r['name'], r['what'], r['old'], r['new'])) +
                  f'<td style="color:{color.get(r["result"], "#4b5a68")};font-weight:700">{WORDS[r["result"]]}</td></tr>' for r in rows)
  return ('<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>固定考題</title><style>'
          'body{font:18px/1.5 "Microsoft JhengHei",sans-serif;background:#e4e8eb;color:#0f1b26;max-width:1000px;margin:30px auto;padding:0 16px}'
          'table{width:100%;border-collapse:separate;border-spacing:0 8px}td{background:#fff;padding:12px 16px}'
          'th{text-align:left;padding:0 16px;color:#4b5a68}</style>'
          '<h1>固定考題：新版比舊版好嗎？</h1><p>重播和模擬只能看出計算有沒有變好，不能代替實車。</p>'
          f'<table><tr><th>考題<th>看什麼<th>舊版<th>新版<th>結果</tr>{cells}</table></html>')


def main(arguments=None):
  p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  p.add_argument('--old', required=True)
  p.add_argument('--new', required=True)
  p.add_argument('--folder', type=Path, default=Path('.analysis/fixed_tests'))
  p.add_argument('--only', default='')
  p.add_argument('--jobs', type=int, default=4)
  a = p.parse_args(arguments)
  questions = [q for q in json.loads((a.folder / 'questions.json').read_text(encoding='utf-8')) if a.only in q['name']]
  folder = a.folder.resolve()
  with ThreadPoolExecutor(a.jobs) as pool:
    jobs = [(pool.submit(ask, a.old, q, folder, 2 * i), pool.submit(ask, a.new, q, folder, 2 * i + 1)) for i, q in enumerate(questions)]
    answers = [(old.result(), new.result()) for old, new in jobs]
  rows = []
  for q, (old, new) in zip(questions, answers, strict=True):
    result, before, after = judge(q, old, new)
    rows.append({'name': q['name'], 'what': q['what'], 'old': before, 'new': after, 'result': result})
    print(f"{WORDS[result]}  {q['name']}  {q['what']}: {before} -> {after}")
    for name, answer in (('old', old), ('new', new)):
      if answer.get('error'):
        print(f"    {name}: {answer['error']}")
  (folder / 'result.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
  (folder / 'result.html').write_text(page(rows), encoding='utf-8')
  return int(any(r['result'] == 'worse' for r in rows))


if __name__ == '__main__':
  sys.exit(main())
