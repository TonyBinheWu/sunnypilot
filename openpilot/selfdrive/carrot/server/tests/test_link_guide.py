import asyncio
import time
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.selfdrive.carrot.server.features import link_guide

pytest.importorskip('cryptography')
from openpilot.sunnypilot.formosalink import connection_status, pairing  # noqa: E402
from openpilot.sunnypilot.formosalink.identity import create  # noqa: E402


class Params(dict):
  def get_bool(self, key):
    return self.get(key) is True

  def put_bool(self, key, value):
    self[key] = value


def ask(tmp_path, steps, **params):
  async def run():
    app = web.Application()
    app['params'], app['formosalink_directory'] = Params(params), tmp_path
    link_guide.register(app)
    async with TestClient(TestServer(app)) as client:
      own = {'Origin': str(client.make_url('')).rstrip('/')}
      return [await steps(client, own), app['params']]
  return asyncio.run(run())


async def read(client, query=''):
  response = await client.get('/api/formosalink' + query)
  assert response.headers['Cache-Control'] == 'no-store'
  return await response.json()


def test_a_device_without_an_account(tmp_path):
  row, _ = ask(tmp_path, lambda client, own: read(client), IsOffroad=True)
  assert row['state'] == 'none' and row['offroad'] and not row['online'] and row['site'] == pairing.DEFAULT_ORIGIN


@pytest.mark.parametrize('online,answer,query,state', [(True, None, '', 'paired'), (False, None, '', 'unknown'), (False, 'revoked', '?ask=1', 'revoked'), (False, None, '?ask=1', 'unknown')])
def test_what_is_known(tmp_path, monkeypatch, online, answer, query, state):
  create(tmp_path, pairing.DEFAULT_ORIGIN)
  monkeypatch.setattr(connection_status, 'is_online', lambda origin: online)
  def status(folder):
    if answer is None:
      raise OSError
    return {'state': answer}
  monkeypatch.setattr(pairing, 'pairing_status', status)
  row, _ = ask(tmp_path, lambda client, own: read(client, query), FormosaLinkEnabled=True)
  assert row['state'] == state


def test_binding_needs_the_ignition_off_and_our_own_page(tmp_path, monkeypatch):
  calls = []
  monkeypatch.setattr(pairing, 'request_pairing', lambda folder: calls.append(folder) or {'state': 'pending', 'url': 'https://x/#pair=1', 'expires_at': time.time() + 600, 'pair_code': 'secret'})

  async def press(client, own):
    foreign = await client.post('/api/formosalink/pair', json={}, headers={'Origin': 'https://evil.example'})
    first = await client.post('/api/formosalink/pair', json={}, headers=own)
    again = await client.post('/api/formosalink/pair', json={}, headers=own)
    return foreign.status, first.status, await first.json(), again.status

  (foreign, first, body, _), params = ask(tmp_path, press)
  assert (foreign, first, body['error']) == (403, 409, 'offroad_required') and not calls and 'FormosaLinkEnabled' not in params
  (foreign, first, body, again), params = ask(tmp_path, press, IsOffroad=True)
  assert (foreign, first, again) == (403, 200, 409) and calls == [tmp_path] and params['FormosaLinkEnabled']
  assert body['url'] == 'https://x/#pair=1' and 'pair_code' not in body


def test_the_link_is_never_in_an_error(tmp_path, monkeypatch):
  def fail(folder):
    raise ValueError('https://x/#pair=1')
  monkeypatch.setattr(pairing, 'request_pairing', fail)

  async def press(client, own):
    response = await client.post('/api/formosalink/pair', json={}, headers=own)
    return response.status, await response.text()
  (status, text), _ = ask(tmp_path, press, IsOffroad=True)
  assert status == 502 and 'pair=' not in text


def test_params_that_do_not_answer():
  assert link_guide._flag(None, 'x') is False and link_guide._flag(SimpleNamespace(get_bool=lambda k: 1 / 0), 'x') is False
