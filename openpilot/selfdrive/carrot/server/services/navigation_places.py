"""Home, work, starred and recent destinations. Kept on the device only."""
import json
import os
from pathlib import Path

RECENT, STARS = 12, 50
SPOTS = ('home', 'work')


def same(a, b):
  return abs(a['latitude'] - b['latitude']) < .0004 and abs(a['longitude'] - b['longitude']) < .0004


class NavigationPlaces:
  def __init__(self, path, check):
    """check: makes a clean {latitude, longitude, place_name} out of anything or raises ValueError, KeyError or TypeError."""
    self.path, self.check = Path(path), check

  def read(self):
    try:
      saved = json.loads(self.path.read_text(encoding='utf-8'))
      return {**{spot: self.check(saved[spot]) if saved.get(spot) else None for spot in SPOTS},
              'stars': [self.check(p) for p in saved.get('stars', [])[:STARS]], 'recent': [self.check(p) for p in saved.get('recent', [])[:RECENT]]}
    except FileNotFoundError:
      pass
    except (ValueError, KeyError, TypeError, AttributeError):
      # Damaged: begin again, but leave the old file for a look
      os.replace(self.path, self.path.with_suffix('.damaged'))
    return {'home': None, 'work': None, 'stars': [], 'recent': []}

  def write(self, value):
    self.path.parent.mkdir(parents=True, exist_ok=True)
    temporary = self.path.with_suffix('.tmp')
    with temporary.open('w', encoding='utf-8') as f:
      json.dump(value, f, ensure_ascii=False)
      f.flush()
      os.fsync(f.fileno())
    os.replace(temporary, self.path)
    return value

  def visited(self, place):
    value = self.read()
    if any(value[spot] and same(place, value[spot]) for spot in SPOTS):
      return value  # has its own button
    value['recent'] = [place, *(p for p in value['recent'] if not same(p, place))][:RECENT]
    return self.write(value)

  def change(self, action, spot=None, place=None):
    if action in ('set', 'star', 'unstar') and place is None:
      raise ValueError('place')
    value = self.read()
    if action == 'set' and spot in SPOTS:
      value[spot] = place
    elif action == 'clear' and spot in SPOTS:
      value[spot] = None
    elif action == 'star':
      if not any(same(p, place) for p in value['stars']):
        value['stars'] = [place, *value['stars']][:STARS]
    elif action == 'unstar':
      value['stars'] = [p for p in value['stars'] if not same(p, place)]
    elif action == 'forget':  # one, or all
      value['recent'] = [p for p in value['recent'] if place and not same(p, place)]
    else:
      raise ValueError('unknown change')
    return self.write(value)
