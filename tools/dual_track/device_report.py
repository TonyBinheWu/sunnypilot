"""Read one existing full-rate segment from a parked, user-specified LAN device into memory."""
import argparse
import io
import ipaddress
import json
import re
import time
from urllib.parse import quote

from .log_report import stream_events, summarize

NETWORKS = tuple(map(ipaddress.ip_network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))
MAX_COMPRESSED = 32 * 1024**2


def report(session, address, *, route_offset=0, segment_offset=1, cameras=None):
  ip = ipaddress.IPv4Address(address)
  if not any(ip in network for network in NETWORKS):
    raise ValueError('use a private LAN address')
  if (type(route_offset) is not int or not 0 <= route_offset <= 999 or
      type(segment_offset) is not int or not 0 <= segment_offset <= 999):
    raise ValueError('invalid page position')
  origin = f'http://{ip}:7000/api/'
  deadline = time.monotonic() + 30

  def fetch(path, limit=2*1024**2):
    with session.get(origin + path, stream=True, timeout=(3, 6), allow_redirects=False,
                     headers={'Accept-Encoding': 'identity'}) as response:
      if response.status_code != 200 or response.headers.get('Content-Encoding', 'identity') != 'identity':
        raise ValueError('segment or metadata unavailable')
      size = int(response.headers.get('Content-Length', 0))
      if not 0 < size <= limit:
        raise ValueError('unbounded data')
      buf = io.BytesIO()
      for chunk in response.iter_content(65536):
        if buf.tell() + len(chunk) > size or time.monotonic() >= deadline:
          raise ValueError('download limit exceeded')
        buf.write(chunk)
      if size != buf.tell():
        raise ValueError('incomplete data')
      buf.seek(0)
      return buf

  def parked():
    with fetch('egpu/model') as raw:
      model = json.load(raw)
    if model['library']['selector']['offroad'] is not True or model['engaged'] is not False:
      raise ValueError('device not confirmed offroad')

  parked()
  # Use only the selected page and a segment ID, never a server-supplied URL.
  with fetch(f'dashcam/routes?limit=1&offset={route_offset}&segment_limit=1') as raw:
    route = json.load(raw)['routes'][0]['route']
  if not re.fullmatch(r'[A-Za-z0-9_:.\-]{1,110}', route) or route in ('.', '..'):
    raise ValueError('invalid route')
  with fetch(f'dashcam/segments/{quote(route, safe="")}?limit=1&offset={segment_offset}') as raw:
    page = json.load(raw)
  segment = page['segments'][0]
  if page['route'] != route or not re.fullmatch(re.escape(route) + r'--[0-9]{1,6}', segment):
    raise ValueError('unexpected segment')
  parked()
  with io.BufferedReader(fetch('dashcam/replay-source/' + quote(segment, safe='') + '/rlog', MAX_COMPRESSED)) as raw:
    return summarize(stream_events(raw), cameras=cameras)


if __name__ == '__main__':
  import requests
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('address', help='LAN IPv4 of the authorized device. Uses local HTTP port 7000.')
  parser.add_argument('--route-offset', type=int, default=0)
  parser.add_argument('--segment-offset', type=int, default=1)
  args = parser.parse_args()
  try:
    with requests.Session() as client:
      client.trust_env = False
      result = report(client, args.address, route_offset=args.route_offset, segment_offset=args.segment_offset)
    print(json.dumps(result, indent=2))
  except Exception as exc:
    # Library errors may echo URLs or record fragments. Keep them out of terminal logs.
    parser.exit(1, f'No report ({type(exc).__name__}). Check offroad state, requested page and full rlog availability.\n')
