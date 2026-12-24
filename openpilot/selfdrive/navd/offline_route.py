"""Routes from OpenStreetMap roads stored on the device, without a network or a key.

Valhalla answers in the form of the Mapbox directions that navd already reads. It runs in a process of its own: a fault in it cannot stop
the navigation, and its memory is given back when nobody asks for a route.

Folder: taiwan.tar (or another country's road network) and lib/ with the unpacked pyvalhalla package.
"""
import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import time

ROOT = Path(os.environ.get('CARROT_ROUTING_DIR', '/data/media/0/carrot/routing'))
TIMEOUT, IDLE = 12., 120.  # s
MAX_POINTS = 25
LIMITS = range(5, 131)  # km/h, anything else is not a posted limit

# For a road without a name. Valhalla itself has no traditional Chinese.
TURNS = {
  'zh': {'left': '左轉', 'right': '右轉', 'sharp left': '左急轉', 'sharp right': '右急轉', 'slight left': '靠左', 'slight right': '靠右',
         'uturn': '迴轉', 'straight': '直行', 'arrive': '抵達目的地', 'on ramp': '進入匝道', 'off ramp': '駛出匝道', 'roundabout': '進入圓環'},
  'ko': {'left': '좌회전', 'right': '우회전', 'sharp left': '좌측 급회전', 'sharp right': '우측 급회전', 'slight left': '왼쪽 방향',
         'slight right': '오른쪽 방향', 'uturn': '유턴', 'straight': '직진', 'arrive': '목적지 도착', 'on ramp': '진입로', 'off ramp': '진출로', 'roundabout': '회전교차로'},
  'en': {'left': 'Turn left', 'right': 'Turn right', 'sharp left': 'Sharp left', 'sharp right': 'Sharp right', 'slight left': 'Keep left',
         'slight right': 'Keep right', 'uturn': 'Make a U-turn', 'straight': 'Go straight', 'arrive': 'You have arrived', 'on ramp': 'Take the ramp', 'off ramp': 'Take the exit',
         'roundabout': 'Enter the roundabout'}}


def network(root=ROOT):
  """The installed road network, or None."""
  try:
    if not (root / 'lib/valhalla/__init__.py').is_file():
      return None
    return next((path for path in sorted(root.glob('*.tar')) if path.stat().st_size > 1_000_000), None)
  except OSError:
    return None


def turn_text(primary, language):
  words = TURNS.get(language[:2], TURNS['en'])
  kind, modifier = primary.get('type', ''), primary.get('modifier', '')
  return words.get('roundabout' if kind in ('roundabout', 'rotary') else kind) or words.get(modifier) or words['straight']


def speed_limits(edges, count):
  """Posted limit of each piece between two route points, as Mapbox lists them."""
  limits = [{'unknown': True}] * count
  for edge in edges:
    limit = edge.get('speed_limit')
    if type(limit) is int and limit in LIMITS:
      for i in range(max(0, edge['begin_shape_index']), min(count, edge['end_shape_index'])):
        limits[i] = {'speed': limit, 'unit': 'km/h'}
  return limits


def complete(response, edges, language):
  """Fill in what navd expects from Mapbox and Valhalla leaves out."""
  leg = response['routes'][0]['legs'][0]
  points = 0
  for step, following in zip(leg['steps'], [*leg['steps'][1:], {}], strict=True):
    # Without a road name the banner repeats the whole spoken sentence.
    sentence = following.get('maneuver', {}).get('instruction')
    points += len(step['geometry']['coordinates']) - 1
    for banner in step.get('bannerInstructions', []):
      if banner['primary'].get('text') in (None, '', sentence):
        banner['primary']['text'] = turn_text(banner['primary'], language)
  leg['annotation'] = {'maxspeed': speed_limits(edges, points)}
  return response


def compute(actor, points, bearing, language):
  places = [{'lat': lat, 'lon': lon, 'type': 'break' if i in (0, len(points) - 1) else 'through'} for i, (lon, lat) in enumerate(points)]
  if bearing is not None:
    places[0].update(heading=round(bearing) % 360, heading_tolerance=90)
  names = {'zh': 'zh-CN', 'ko': 'ko-KR', 'ja': 'ja-JP'}
  response = json.loads(actor.route(json.dumps({
    'locations': places, 'costing': 'auto', 'format': 'osrm', 'shape_format': 'geojson', 'banner_instructions': True,
    'language': names.get(language[:2], 'en-US'), 'units': 'kilometers'})))
  shape = []
  for step in response['routes'][0]['legs'][0]['steps']:
    shape.extend(step['geometry']['coordinates'][1 if shape else 0:])
  edges = []
  try:
    # The route is already on the roads, so its edges only have to be walked.
    edges = json.loads(actor.trace_attributes(json.dumps({
      'shape': [{'lat': lat, 'lon': lon} for lon, lat in shape], 'costing': 'auto', 'shape_match': 'walk_or_snap',
      'filters': {'attributes': ['edge.speed_limit', 'edge.begin_shape_index', 'edge.end_shape_index'], 'action': 'include'}})))['edges']
  except Exception:  # noqa: BLE001 - the limits are an extra, the route is complete without them
    pass
  return complete(response, edges, language)


def worker(root):
  os.nice(10)
  answers = os.fdopen(os.dup(1), 'w')
  os.dup2(2, 1)  # the library writes its log to stdout
  sys.path.insert(0, str(root / 'lib'))
  from valhalla import Actor, get_config
  config = get_config(tile_extract=str(network(root)), tile_dir='', verbose=False)
  config['service_limits']['trace'].update(max_distance=1_000_000., max_shape=50_000)  # speed limits of a route across the country
  actor = Actor(config)
  for line in sys.stdin:
    try:
      result = compute(actor, **json.loads(line))
    except Exception as exc:  # noqa: BLE001 - no road nearby, another country or no connection
      result = {'error': type(exc).__name__}
    answers.write(json.dumps(result) + '\n')
    answers.flush()


class OfflineRouter:
  """Used by one thread at a time."""
  def __init__(self, root=ROOT, command=None):
    self.root = Path(root)
    self.command = command or [sys.executable, '-m', 'openpilot.selfdrive.navd.offline_route', str(self.root)]
    self.process = None
    self.used = 0.

  def available(self):
    return network(self.root) is not None

  def route(self, points, bearing, language):
    """A directions response, or None when this map has no route."""
    if not self.available() or not 2 <= len(points) <= MAX_POINTS:
      return None
    request = {'points': [[float(lon), float(lat)] for lon, lat in points], 'bearing': None if bearing is None else float(bearing), 'language': language}
    try:
      if self.process is None or self.process.poll() is not None:
        self.close()
        self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
      self.process.stdin.write(json.dumps(request).encode() + b'\n')
      self.process.stdin.flush()
      response = json.loads(self._answer(time.monotonic() + TIMEOUT))
      self.used = time.monotonic()
      return response if response.get('routes') else None
    except (OSError, ValueError, TimeoutError):
      self.close()
      return None

  def _answer(self, deadline):
    data = bytearray()
    with selectors.DefaultSelector() as ready:
      ready.register(self.process.stdout, selectors.EVENT_READ)
      while not data.endswith(b'\n'):
        if not ready.select(max(0., deadline - time.monotonic())):
          raise TimeoutError
        chunk = os.read(self.process.stdout.fileno(), 1 << 16)
        if not chunk or len(data) > 32 << 20:
          raise ValueError('no answer')
        data += chunk
    return data

  def rest(self):
    """Give the memory back after a while without a request."""
    if self.process is not None and time.monotonic() - self.used > IDLE:
      self.close()

  def close(self):
    process, self.process = self.process, None
    if process is not None:
      process.kill()
      process.wait()
      process.stdin.close()
      process.stdout.close()



if __name__ == '__main__':
  worker(Path(sys.argv[1]))
