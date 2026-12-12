"""Compare a parked device's running revision, disk HEAD and model policy. GET only."""
import argparse
import http.client
import ipaddress
import json
import re
import time

LAN = tuple(ipaddress.ip_network(n) for n in ('192.168.0.0/16', '172.16.0.0/12', '10.0.0.0/8'))
LIMIT = 2 * 1024**2
PARAMS = ('GitCommit,GitBranch,DeviceType,IsOnroad,IsOffroad,IsEngaged,ForceOffroad,ForceOffroadActive,ForceOffroadObserver,UsbGpuLoading,UsbGpuActive')
CANDIDATE = 'codex/dual-track-c4-1212'


class Blocked(ValueError):
  pass


def require(ok, reason):
  if not ok:
    raise Blocked(reason)


def unique(pairs):
  record = dict(pairs)
  require(len(record) == len(pairs), 'duplicate response field')
  return record


def read_json(address, path):
  # A direct numeric HTTP connection cannot follow redirects, resolve names,
  # inherit proxy settings or send cookies to another host.
  conn = http.client.HTTPConnection(address, 7000, timeout=4)
  try:
    conn.request('GET', '/api/' + path, headers={'Accept-Encoding': 'identity', 'Cache-Control': 'no-cache'})
    response = conn.getresponse()
    require(response.status == 200 and response.getheader('Content-Encoding', 'identity') == 'identity',
            'unexpected HTTP response')
    size = int(response.getheader('Content-Length', '0'))
    require(0 < size <= LIMIT, 'missing or invalid content length')
    data = response.read(size)
    require(len(data) == size, 'incomplete reply')
    return json.loads(data, object_pairs_hook=unique)
  finally:
    conn.close()


def check(address, expected, *, installed=False, device='mici', fetch=read_json,
          clock=time.time):  # noqa: TID251 - compare the server's Unix checked_at, never use wall time for deadlines.
  try:
    ip = ipaddress.IPv4Address(address)
  except ValueError:
    raise Blocked('private IPv4 required') from None
  require(any(ip in network for network in LAN), 'private IPv4 required')
  require(device in ('tizi', 'mici') and re.fullmatch(r'[0-9a-f]{40}', expected), 'device or expected commit invalid')
  branch = CANDIDATE if installed else 'carrot-wip'
  deadline = time.monotonic() + 20

  def get(path):
    response = fetch(str(ip), path)
    require(time.monotonic() < deadline, 'snapshot deadline exceeded')
    require(isinstance(response, dict) and response.get('ok') is True, 'unavailable device state')
    return response

  def parked():
    values = get('params_bulk?names=' + PARAMS)['values']
    require(values.get('DeviceType') == device, 'different device type')
    require(values.get('IsOffroad') is True and all(values.get(k) is False for k in (
      'IsOnroad', 'IsEngaged', 'ForceOffroad', 'ForceOffroadActive', 'ForceOffroadObserver', 'UsbGpuLoading', 'UsbGpuActive')),
      'offroad state not independently confirmed')
    require(values.get('GitCommit') == expected and values.get('GitBranch') == branch, 'unexpected running revision')
    force = get('device/forced_offroad')
    require(all(force.get(k) is False for k in ('requested', 'active', 'pending')), 'forced offroad unavailable or pending')

  parked()
  git = get('tools/git_status')
  require(git.get('available') is True and git.get('state') == 'ok' and type(git.get('checked_at')) is int
          and -5 <= clock() - git['checked_at'] <= 120, 'unavailable or stale Git status')
  require(git.get('branch') == branch and git.get('upstream') == 'origin/' + branch and
          git.get('head') == git.get('target_head') == expected and
          all(type(git.get(k)) is int and git[k] == 0 for k in ('ahead', 'behind')), 'disk or tracked branch mismatch')
  require((git.get('auto_update') or {}).get('status') not in ('pulling', 'error', 'failed'), 'updater busy or failed')
  gpu = get('egpu/model')
  selector = gpu['library']['selector']
  require(gpu.get('engaged') is False and gpu.get('active') is False and selector.get('offroad') is True
          and selector.get('internal_build_failed') is False and selector.get('runtime') is None,
          'model active, local build failed or state unknown')
  boot = selector['boot']
  require(type(boot.get('small')) is str and bool(boot['small']) and isinstance(selector.get('failed'), list)
          and boot['small'] not in selector['failed'], 'local selection unavailable or failed')
  job = selector.get('job')
  require(isinstance(job, dict) and (not job or job.get('state') == 'saved'), 'model job busy or failed')
  if installed:
    require(selector.get('standard_only') is True and boot.get('primary') == 'internal', 'local-only boot not confirmed')
  parked()
  return {'snapshot_matches': True, 'phase': 'after' if installed else 'before', 'device_type': device,
          'branch': branch, 'revision': expected, 'writes': 0}


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('address', help='authorized LAN IPv4, local HTTP only')
  parser.add_argument('expected', help='full running commit expected at this phase')
  parser.add_argument('--device', choices=('mici', 'tizi'), default='mici')
  parser.add_argument('--installed', action='store_true', help='check candidate after a separately authorized reboot')
  args = parser.parse_args()
  try:
    print(json.dumps(check(args.address, args.expected, installed=args.installed, device=args.device)))
  except Blocked as exc:
    parser.exit(2, f'Blocked: {exc}\n')
  except Exception as exc:
    parser.exit(2, f'No trustworthy snapshot ({type(exc).__name__}).\n')
