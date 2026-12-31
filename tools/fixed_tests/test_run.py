import json

import pytest

from tools.fixed_tests import run


@pytest.mark.parametrize('question,old,new,result', [
  ({}, 10., 5., 'better'), ({}, 5., 10., 'worse'), ({}, 10., 10.1, 'same'), ({'tolerance': 1.}, 5., 5.9, 'same'),
  ({'fine': 4.}, 0., 2.4, 'fine'), ({'fine': 4.}, 0., 4.5, 'worse'), ({'most': 6.}, 9., 7., 'worse'),
  ({}, None, 3., 'new'), ({'most': 0.}, None, 1., 'worse'), ({}, 3., None, 'unknown'),
])
def test_judge(question, old, new, result):
  assert run.judge(question, {'value': old}, {'value': new})[0] == result


@pytest.mark.parametrize('new,result', [([1., 2.], 'same'), ([1., 2.1], 'worse'), ([1.], 'unknown'), (None, 'unknown')])
def test_the_whole_output(new, result):
  assert run.judge({'expect': 'same'}, {'series': [1., 2.]}, {'series': new})[0] == result


def test_a_run_ends_with_1_when_something_got_worse(tmp_path, monkeypatch, capsys):
  (tmp_path / 'questions.json').write_text(json.dumps([{'name': 'a <b>', 'what': 'x', 'check': 'lines'}, {'name': 'c', 'what': 'y', 'check': 'lines'}]))
  values = {('old', 'a <b>'): 2., ('new', 'a <b>'): 1., ('old', 'c'): 1., ('new', 'c'): 2.}
  monkeypatch.setattr(run, 'ask', lambda tree, q, folder, number: {'value': values[tree, q['name']]})
  assert run.main(['--old', 'old', '--new', 'new', '--folder', str(tmp_path)]) == 1
  assert [row['result'] for row in json.loads((tmp_path / 'result.json').read_text(encoding='utf-8'))] == ['better', 'worse']
  assert 'a &lt;b&gt;' in (tmp_path / 'result.html').read_text(encoding='utf-8') and '變差' in capsys.readouterr().out
  assert run.main(['--old', 'old', '--new', 'new', '--folder', str(tmp_path), '--only', 'a']) == 0


def test_a_check_that_fails_is_told(tmp_path):
  answer = run.ask('.', {'check': 'lines', 'side': 'left', 'from': 0, 'to': 1, 'measure': 'held', 'log': 'missing.zst'}, tmp_path, 0)
  assert answer['value'] is None and answer['error']
