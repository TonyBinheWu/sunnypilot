"""The wrap of our own car from the wrap center: pattern, film, two more colors, roof, rims and tinted windows. Names and shader are the ones of the
cockpit, carrot/web/src/features/cockpit/wrap_patterns.json, and the text is read as in wrap.js beside it. A picture only."""
import json
from pathlib import Path
import re
from typing import NamedTuple

FILE = Path(__file__).resolve().parents[1] / 'carrot/web/src/features/cockpit/wrap_patterns.json'
MOST = 12  # kept in the collection
HEX = '#[0-9a-f]{6}'


class Wrap(NamedTuple):
  pattern: int
  film: int
  second: int              # colors as 0xRRGGBB
  accent: int
  roof: int | None         # None: like the body
  rims: int | None         # None: as they are
  glass: float             # 0 to 1


def _load():
  try:
    data = json.loads(FILE.read_bytes())
    return [row['id'] for row in data['patterns']], [row['id'] for row in data['films']], '\n'.join(data['glsl'])
  except (OSError, ValueError, KeyError, TypeError):
    return [], [], ''


PATTERNS, FILMS, GLSL = _load()
RULE = re.compile(rf"({'|'.join(PATTERNS) or '(?!)'})/({'|'.join(FILMS) or '(?!)'})/({HEX})/({HEX})/({HEX}|-)/({HEX}|-)/(\d{{1,2}}|100)", re.ASCII)


def wrap_text(value):
  """The text as it is stored, '' without a valid one."""
  text = value.strip().lower() if isinstance(value, str) else ''
  return text if RULE.fullmatch(text) else ''


def design_list(value):
  """The collection: designs with the color of the car in front, separated by commas."""
  rows = []
  for text in value.split(',')[:4 * MOST] if isinstance(value, str) else ():
    text = text.strip().lower()
    color, _, wrap = text.partition('/')
    if re.fullmatch(HEX, color) and wrap_text(wrap) and text not in rows:
      rows.append(text)
  return ','.join(rows[:MOST])


def own_wrap(value):
  found = RULE.fullmatch(wrap_text(value))
  if found is None:
    return None
  pattern, film, second, accent, roof, rims, glass = found.groups()
  color = lambda text: None if text == '-' else int(text[1:], 16)  # noqa: E731
  return Wrap(PATTERNS.index(pattern), FILMS.index(film), color(second), color(accent), color(roof), color(rims), int(glass) / 100)
