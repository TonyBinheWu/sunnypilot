import struct

from openpilot.system.ubloxd import gnss_choice as g


def nav_sat(**used):
  rows = [(system, flags) for name, count in used.items() for system, flags in [(getattr(g, name), 8)] * count] + [(g.GLONASS, 0)]
  payload = struct.pack('<IBBH', 1, 1, len(rows), 0) + b''.join(struct.pack('<BBBbhhI', s, i, 30, 45, 90, 0, f) for i, (s, f) in enumerate(rows))
  body = b'\x01\x35' + struct.pack('<H', len(payload)) + payload
  return b'\xb5\x62' + body + g.checksum(body)


def test_the_configuration_has_the_form_of_the_receiver():
  for name, off in (('beidou', g.GLONASS), ('glonass', g.BEIDOU)):
    message = g.config(name)
    assert message[:4] == b'\xb5\x62\x06\x3e' and struct.unpack_from('<H', message, 4)[0] == len(message) - 8 == 4 + 8 * 7
    assert message[-2:] == g.checksum(message[2:-2]) and message[9] == 7
    rows = [struct.unpack_from('<BBBBI', message, 10 + 8 * i) for i in range(7)]
    assert sum(row[1] for row in rows) <= 32 and all(row[1] <= row[2] for row in rows)
    on = {row[0] for row in rows if row[4] & 1}
    assert {g.GPS, g.QZSS, g.GALILEO} <= on and off not in on and not {g.GLONASS, g.BEIDOU} <= on


def test_beidou_stays_only_where_it_is_heard(tmp_path):
  for heard, wanted in ((9, 'beidou'), (1, 'glonass')):
    path = tmp_path / str(heard) / 'gnss.json'
    choice = g.GnssChoice(path)
    assert choice.name == 'beidou' and not choice.decided
    choice.started('beidou')
    stream, found = nav_sat(GPS=8, GALILEO=4, BEIDOU=heard) * g.LOOKS, None
    for _ in range(50):
      assert choice.listen(nav_sat(GPS=3)) is None  # below a roof nothing is counted
    assert choice.looks == 0
    for i in range(0, len(stream), 61):  # cut anywhere, as the port gives it
      found = choice.listen(stream[i:i + 61]) or found
    assert found == wanted
    assert g.GnssChoice(path).name == wanted and g.GnssChoice(path).decided


def test_noise_and_a_refused_configuration_decide_nothing(tmp_path):
  choice = g.GnssChoice(tmp_path / 'gnss.json')
  choice.started('beidou')
  broken = bytearray(nav_sat(GPS=8, BEIDOU=9))
  broken[20] ^= 1
  assert choice.listen(bytes(broken) + b'\xb5\x62\x01\x35\xff\xff' + b'x' * 40) is None and choice.looks == 0
  choice.listen(nav_sat(GPS=8, BEIDOU=9))
  assert choice.looks == 1
  choice.started('')
  choice.listen(nav_sat(GPS=8, BEIDOU=9))
  assert choice.looks == 0 and not (tmp_path / 'gnss.json').exists()
  (tmp_path / 'gnss.json').write_text('{"systems": "x"}')
  assert g.GnssChoice(tmp_path / 'gnss.json').name == 'beidou'
