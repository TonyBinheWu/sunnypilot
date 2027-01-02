import json

import pytest

from openpilot.selfdrive.ui.own_wrap import FILE, FILMS, GLSL, MOST, PATTERNS, design_list, own_wrap, wrap_text

ONE = 'shards/satin/#20262e/#00a79a/#14171b/-/45'


def test_the_text_of_the_cockpit():
  wrap = own_wrap(ONE.upper())
  assert (PATTERNS[wrap.pattern], FILMS[wrap.film], *wrap[2:]) == ('shards', 'satin', 0x20262E, 0x00A79A, 0x14171B, None, .45)
  assert wrap_text(ONE) == ONE


@pytest.mark.parametrize('bad', ['', None, 5, ONE + '/1', ONE.replace('45', '101'), ONE.replace('shards', '../x'),
                                 ONE.replace('#20262e', 'red'), ONE + '\n\n/'])
def test_nothing_else_is_stored(bad):
  assert wrap_text(bad) == '' and own_wrap(bad) is None


def test_the_collection():
  designs = [f'#0000{i:02x}/{ONE}' for i in range(20)]
  assert design_list(','.join(designs[:2] * 3 + ['#12/x'])) == ','.join(designs[:2])
  assert len(design_list(','.join(designs)).split(',')) == MOST and design_list(None) == ''


def test_the_sets_are_whole_and_the_shader_has_every_pattern():
  for row in json.loads(FILE.read_bytes())['sets']:
    assert design_list(row['design']) == row['design']
  assert all(f'if(kind=={i})' in GLSL for i in range(1, len(PATTERNS))) and 'void wrapFilm(' in GLSL


def test_the_settings_of_the_web_keep_it():
  from openpilot.selfdrive.carrot.server.services.web_settings import sanitize_web_settings
  kept = sanitize_web_settings({'vision_vehicle_wrap': ONE, 'vision_vehicle_wraps': '#ffffff/' + ONE})
  assert kept['vision_vehicle_wrap'] == ONE and kept['vision_vehicle_wraps'] == '#ffffff/' + ONE
  assert sanitize_web_settings({'vision_vehicle_wrap': '<b>'})['vision_vehicle_wrap'] == ''
