"""Routes from OpenStreetMap roads stored on the device, without a network or a key.

Valhalla answers in the form of the OSRM directions that navd reads. It runs in a process of its own: a fault in it cannot stop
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
STATE_PATH = Path('/dev/shm/carrot_nav_route.json')  # what navd says about the route
TIMEOUT, IDLE = 12., 120.  # s
MAX_POINTS = 25
MAX_STOPS = 5  # that the driver adds
# What the driver can choose between
STYLES = {'fast': {}, 'free': {'use_highways': 0., 'use_tolls': 0.}, 'short': {'shortest': True}}
FREEWAYS = {'1', '2', '3', '3甲', '4', '5', '6', '8', '10'}
BESIDE = 3000.  # m of the route before and after a place that is looked at for the time it costs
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
  """Posted limit of each piece between two route points."""
  limits = [{'unknown': True}] * count
  for edge in edges:
    limit = edge.get('speed_limit')
    if type(limit) is int and limit in LIMITS:
      for i in range(max(0, edge['begin_shape_index']), min(count, edge['end_shape_index'])):
        limits[i] = {'speed': limit, 'unit': 'km/h'}
  return limits


def complete(response, edges, language):
  """Fill in what navd expects and Valhalla leaves out."""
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


def locations(points, stops=False):
  # At a stop it is allowed to turn round. One leg in any case, navd reads only the first.
  middle = 'via' if stops else 'through'
  return [{'lat': lat, 'lon': lon, 'type': 'break' if i in (0, len(points) - 1) else middle} for i, (lon, lat) in enumerate(points)]


def compute(actor, points, bearing, language, style='fast', stops=False):
  places = locations(points, stops)
  if bearing is not None:
    places[0].update(heading=round(bearing) % 360, heading_tolerance=90)
  names = {'zh': 'zh-CN', 'ko': 'ko-KR', 'ja': 'ja-JP'}
  def ask():
    return json.loads(actor.route(json.dumps({
      'locations': places, 'costing': 'auto', 'costing_options': {'auto': STYLES[style]}, 'format': 'osrm', 'shape_format': 'geojson', 'banner_instructions': True,
      'language': names.get(language[:2], 'en-US'), 'units': 'kilometers'})))
  try:
    response = ask()
  except Exception:  # noqa: BLE001 - perhaps no road goes on in our direction, then any will do
    if places[0].pop('heading', None) is None:
      raise
    places[0].pop('heading_tolerance')
    response = ask()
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


def decode(text):
  """Points [lon, lat] of an encoded line with six digits."""
  points, at, lat, lon = [], 0, 0, 0
  while at < len(text):
    change = []
    for _ in range(2):
      value = shift = 0
      while True:
        byte = ord(text[at]) - 63
        at += 1
        value |= (byte & 31) << shift
        shift += 5
        if byte < 32:
          break
      change.append(~(value >> 1) if value & 1 else value >> 1)
    lat, lon = lat + change[0], lon + change[1]
    points.append([round(lon * 1e-6, 5), round(lat * 1e-6, 5)])
  return points


def thin(points, most=500):
  """Fewer points for a line on an overview map: those that matter most for its shape stay."""
  if len(points) <= most:
    return points
  tolerance = 3e-5
  while True:
    keep, parts = {0, len(points) - 1}, [(0, len(points) - 1)]
    while parts:
      first, last = parts.pop()
      (ax, ay), (bx, by) = points[first], points[last]
      dx, dy = bx - ax, by - ay
      size = (dx * dx + dy * dy) or 1.
      worst, where = tolerance ** 2, None
      for i in range(first + 1, last):
        x, y = points[i]
        t = min(1., max(0., ((x - ax) * dx + (y - ay) * dy) / size))
        gap = (x - ax - t * dx) ** 2 + (y - ay - t * dy) ** 2
        if gap > worst:
          worst, where = gap, i
      if where is not None:
        keep.add(where)
        parts += [(first, where), (where, last)]
    if len(keep) <= most:
      return [points[i] for i in sorted(keep)]
    tolerance *= 1.7


def main_roads(maneuvers, length):
  """The one or two roads that make up most of a route."""
  ways = {}
  for m in maneuvers:
    names = m.get('street_names') or m.get('begin_street_names') or []
    number = next((n for n in names if n[:1].isdigit()), '')
    if number:
      key = ('freeway' if m.get('highway') and number in FREEWAYS else 'road', number)
    elif names:
      key = ('name', names[0])
    else:
      continue
    ways[key] = ways.get(key, 0.) + m['length']
  best = sorted(ways.items(), key=lambda w: -w[1])[:2]
  return [{'kind': kind, 'name': name} for i, ((kind, name), way) in enumerate(best) if i == 0 or way > .2 * length]


def travel(actor, points, style='fast', stops=False, bearing=None):
  places = locations(points, stops)
  if bearing is not None:
    places[0].update(heading=round(bearing) % 360, heading_tolerance=90)
  return json.loads(actor.route(json.dumps({'locations': places, 'costing': 'auto', 'costing_options': {'auto': STYLES[style]}, 'units': 'kilometers', 'language': 'en-US'})))['trip']


def choices(actor, points, bearing=None):
  """One route of each style. The same way twice is shown once."""
  found = []
  for style in STYLES:
    trip = travel(actor, points, style, True, bearing)
    length, seconds = trip['summary']['length'], trip['summary']['time']
    if any(abs(r['distance'] - length * 1000) < 100 and abs(r['duration'] - seconds) < 45 for r in found):
      continue
    maneuvers = [m for leg in trip['legs'] for m in leg['maneuvers']]
    shape = [p for leg in trip['legs'] for p in decode(leg['shape'])]
    found.append({'style': style, 'distance': round(length * 1000), 'duration': round(seconds), 'toll': bool(trip['summary'].get('has_toll')),
                  'roads': main_roads(maneuvers, length), 'coordinates': thin(shape)})
  return found


def times(actor, start, places):
  """[seconds, metres] to each place, or None."""
  result = []
  for place in places:
    try:
      summary = travel(actor, [start, place])['summary']
      result.append([round(summary['time']), round(summary['length'] * 1000)])
    except Exception:  # noqa: BLE001 - an island, or no road nearby
      result.append(None)
  return result


def detours(actor, tests):
  """Seconds that a stop costs. Each test: the route before it, the place, the route after it."""
  result = []
  for before, place, after in tests:
    try:
      result.append(max(0, round(travel(actor, [before, place, after], stops=True)['summary']['time'] - travel(actor, [before, after])['summary']['time'])))
    except Exception:  # noqa: BLE001
      result.append(None)
  return result


ASK = {'choices': choices, 'times': times, 'detours': detours}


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
      request = json.loads(line)
      ask = request.pop('ask', None)
      result = {'answer': ASK[ask](actor, **request)} if ask else compute(actor, **request)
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

  def route(self, points, bearing, language, style='fast', stops=False):
    """A directions response, or None when this map has no route."""
    if not self.available() or not 2 <= len(points) <= MAX_POINTS:
      return None
    response = self.request({'points': [[float(lon), float(lat)] for lon, lat in points], 'bearing': None if bearing is None else float(bearing), 'language': language,
                             'style': style if style in STYLES else 'fast', 'stops': bool(stops)})
    return response if response and response.get('routes') else None

  def ask(self, question, **values):
    """choices, times or detours, or None."""
    response = self.request({'ask': question, **values}) if self.available() else None
    return response.get('answer') if response else None

  def request(self, request):
    try:
      if self.process is None or self.process.poll() is not None:
        self.close()
        self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
      self.process.stdin.write(json.dumps(request).encode() + b'\n')
      self.process.stdin.flush()
      response = json.loads(self._answer(time.monotonic() + TIMEOUT))
      self.used = time.monotonic()
      return response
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
