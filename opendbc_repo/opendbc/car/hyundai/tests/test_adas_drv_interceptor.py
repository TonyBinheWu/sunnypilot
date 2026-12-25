# ruff: noqa: E501
"""VECTORS were made by sunnypilot/opendbc e6e651e89 (hkg-adas-ecu-drv-interceptor-sim-new) itself.

Bit 101 of 0x12A is clear in them: two overlapping fields of its DBC bring it back there, although its code means to clear it.
"""
from types import SimpleNamespace

import pytest

from opendbc.car.hyundai import adas_drv_interceptor as adi
from opendbc.car.hyundai.values import HyundaiExtFlags, HyundaiFlags

VECTORS = [
  {'f': 'request', 'long': True, 'out': '6acd00000500014f'},
  {'f': 'request', 'long': False, 'out': 'a6a5000005000103'},
  {'f': 'camera', 'a': 80, 'stock': '50110052e44da7f2370d9e260e271365', 'press': False, 'active': False, 'torque': 282, 'out': 'af000052e4358af2370d9e260e271365'},
  {'f': 'steer', 'stock': '659000e8f54ee7810031f636d8500000', 'press': False, 'active': False, 'torque': 282, 'icon': True, 'out': '942500e881340a000031f636d8640000'},
  {'f': 'near', 'stock': '5aa300165a67036f9b540d6b8f0be21124179c3dd9f73817ce6e118d264aad6c', 'lc': 0, 'active': False, 'hidden': [], 'out': '15a000025867036f9b540d6b8f0be21124179c3dd9f73817ce6e118d264aad6c'},
  {'f': 'camera', 'a': 272, 'stock': 'bb2d000faf94acd1cf12c190230c0000000000000000000000000000b5769fa0', 'press': False, 'active': False, 'torque': 212, 'out': '8148000fafa889d0cf12c190230c0000000000000000000000000000b5769fa0'},
  {'f': 'steer', 'stock': '7ad700659ce2b10c0012ebf990d10000', 'press': False, 'active': False, 'torque': 212, 'icon': True, 'out': '9f39006580a8090c0012ebf990640000'},
  {'f': 'near', 'stock': 'b0d7ec0b3e97818ecb96c4dbadbe172296d5234a42b24c6ba4e6ed24ec636a8a', 'lc': 1, 'active': False, 'hidden': ['LF'], 'out': '1d4d0007381700880096c4dbadbe172296d5234a42b24c6ba4e6ed24ec636a8a'},
  {'f': 'camera', 'a': 80, 'stock': 'b2d4001e5866279238aaf84e58056d8f', 'press': True, 'active': False, 'torque': 314, 'out': '20eb001e58740a9338aaf84e58056d8f'},
  {'f': 'steer', 'stock': '250c00a3c55018300132555fd2350000', 'press': True, 'active': False, 'torque': 314, 'icon': True, 'out': '2d5b00a381740a010132555fd2640000'},
  {'f': 'near', 'stock': '29fb388c22e44cb637f01210c3707a90b405420fb169779edfb5b9342405157f', 'lc': 2, 'active': False, 'hidden': ['RF'], 'out': '14fd008820e44cb637000000c2707a90b405420fb169779edfb5b9342405157f'},
  {'f': 'camera', 'a': 272, 'stock': 'f11400ae62d11e807e30766d1807000000000000000000000000000087a766ec', 'press': True, 'active': False, 'torque': 80, 'out': '026d00ae62a108817e30766d1807000000000000000000000000000087a766ec'},
  {'f': 'steer', 'stock': 'e3cf002afffcd3c12030905755750000', 'press': True, 'active': False, 'torque': 80, 'icon': True, 'out': 'cbd6002a83a008012030905755640000'},
  {'f': 'near', 'stock': 'e2cbeaee82af2c7d696cf46b977c090af4e146f6d03110ab86efde139eeabac3', 'lc': 3, 'active': False, 'hidden': [], 'out': 'da5900ee80af2c7d696cf46b977c090af4e146f6d03110ab86efde139eeabac3'},
  {'f': 'camera', 'a': 80, 'stock': '64ad008ef2d3b1925e1302ca57501fe0', 'press': False, 'active': True, 'torque': -63, 'out': '9e84008ef28397925e1302ca57501fe0'},
  {'f': 'steer', 'stock': '98c700578fe0feb13102a559cd9f0000', 'press': False, 'active': True, 'torque': -63, 'icon': False, 'out': '782c0057438217003102a559cd640000'},
  {'f': 'near', 'stock': '4b14267f1b037494dd1c01cc6adfc974d1729a11fe2008d737e8f517d69ed6f1', 'lc': 4, 'active': True, 'hidden': ['LF'], 'out': '75ad007319030090001c01cc6adfc974d1729a11fe2008d737e8f517d69ed6f1'},
  {'f': 'camera', 'a': 272, 'stock': 'dd54004529825e71451971b21a01000000000000000000000000000036fb94b3', 'press': False, 'active': True, 'torque': -67, 'out': '09f40045297a5770451971b21a01000000000000000000000000000036fb94b3'},
  {'f': 'steer', 'stock': '6f7c00d2708315722100db4852eb0000', 'press': False, 'active': True, 'torque': -67, 'icon': False, 'out': '934700d2407a17022100db4852640000'},
  {'f': 'near', 'stock': '4f3ac362881215e31ed32cab3d56d55807afc6053558cef092a9317629b2ff5a', 'lc': 5, 'active': True, 'hidden': ['RF'], 'out': '52510076891215e31e0300003c56d55807afc6053558cef092a9317629b2ff5a'},
  {'f': 'camera', 'a': 80, 'stock': '618f002b3839659c78fdf91d0aaa627e', 'press': True, 'active': True, 'torque': -324, 'out': '0854002b3879559d78fdf91d0aaa627e'},
  {'f': 'steer', 'stock': '323e0037c1eaaac411239549cf700000', 'press': True, 'active': True, 'torque': -324, 'icon': False, 'out': '463800374178150511239549cf640000'},
  {'f': 'near', 'stock': 'e66105bd83af633f509fdc659c471564d277b4eab08215df3c101b7fe7f9a014', 'lc': 6, 'active': True, 'hidden': [], 'out': 'd5d100b981af633f509fdc659c471564d277b4eab08215df3c101b7fe7f9a014'},
  {'f': 'camera', 'a': 272, 'stock': 'b78a002a02f2fd707628d26611080000000000000000000000000000d952bcd1', 'press': True, 'active': True, 'torque': 56, 'out': '6386002a0270d8717628d26611080000000000000000000000000000d952bcd1'},
  {'f': 'steer', 'stock': 'b8e5003b898c94a82021bb3b9e900000', 'press': True, 'active': True, 'torque': 56, 'icon': False, 'out': '5d59003b417018092021bb3b9e640000'},
  {'f': 'near', 'stock': '7f84267c2e8cc2d45fccd096cf05ae2ec55c4343bc9c2c4859470c014e0c4b25', 'lc': 7, 'active': True, 'hidden': ['LF'], 'out': '3894007c290c00d000ccd096cf05ae2ec55c4343bc9c2c4859470c014e0c4b25'},
  {'f': 'beat', 'out': ['9628000005000101000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000004f090000', 'c4f6010005000101000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000004f090000', '1384020005000101000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000004f090000']},
]
MS = 1_000_000


def rows(kind):
  return [row for row in VECTORS if row['f'] == kind]


def test_request_is_the_same_as_upstream():
  for row in rows('request'):
    assert adi.request(0, row['long']).hex() == row['out']


@pytest.mark.parametrize('row', rows('camera') + rows('steer') + rows('near'))
def test_frames_are_the_same_as_upstream(row):
  stock, out = bytes.fromhex(row['stock']), bytes.fromhex(row['out'])
  if row['f'] == 'camera':
    ours = adi.camera_frame(row['a'], stock, out[2], row['press'], row['active'], row['torque'])
  elif row['f'] == 'steer':
    ours = adi.steering_frame(stock, out[2], row['press'], row['active'], row['torque'], row['icon'])
  else:
    ours = adi.neighbor_frame(stock, out[2], row['lc'], row['active'], row['hidden'])
  assert ours.hex() == out.hex()


def test_a_link_needs_an_advancing_and_confirmed_heartbeat():
  first, second, third = (bytes.fromhex(x) for x in rows('beat')[0]['out'])
  link = adi.InterceptorLink(True)
  link.observe(first, 10 * MS)
  assert not link.present(11 * MS)
  link.observe(second, 30 * MS)
  assert link.present(31 * MS) and link.active(31 * MS)
  assert not link.present(200 * MS), 'silent'
  link.observe(third, 50 * MS)
  link.observe(third, 60 * MS)
  assert not link.present(61 * MS), 'the same counter again'
  plain = adi.InterceptorLink(False)
  plain.observe(first, 10 * MS)
  plain.observe(second, 30 * MS)
  assert plain.present(31 * MS) and not plain.active(31 * MS), 'other features than we asked for'
  broken = bytearray(second)
  broken[4] ^= 1
  assert adi.decode_heartbeat(bytes(broken)) is None and adi.decode_heartbeat(second[:32]) is None


def test_the_ecu_keeps_the_wheel_in_an_emergency_and_we_begin_again_after_it():
  quiet = bytes(16)
  assert adi.stock_emergency(quiet) == (False, False)
  steering = bytearray(16)
  adi._set(steering, 52, 2, 1)
  assert adi.stock_emergency(steering) == (False, True), 'ordinary lane following is no emergency'
  for start, size, value in ((57, 3, 1), (64, 1, 1), (68, 2, 1), (90, 3, 3), (93, 1, 1), (101, 1, 1)):
    warning = bytearray(steering)
    adi._set(warning, start, size, value)
    assert adi.stock_emergency(warning) == (True, True)
  angle = bytearray(24)
  adi._set(angle, 56, 2, 1)
  assert adi.stock_emergency(quiet, angle) == (True, True)

  stock = adi.StockSteering()
  assert not stock.update(False, True, True) and not stock.passthrough
  stock.update(True, True, True)
  assert stock.passthrough
  for _ in range(adi.STEER_FRESH_FRAMES - 1):
    stock.update(True, True, False)
    assert stock.passthrough
  assert stock.update(True, True, False) and not stock.passthrough, 'its frames stopped'
  assert stock.update(False, False, True) and not stock.update(False, False, True)


def test_the_button_is_pressed_only_until_the_icon_was_seen():
  button = adi.LfaButton()
  presses = [button.update(i // 5, 0) for i in range(200)]
  assert 4 <= sum(presses) <= 8
  button.update(8, 2)
  assert not any(button.update(9 + i // 5, 0) for i in range(200))
  silent = adi.LfaButton()
  assert not any(silent.update(3, 0) for _ in range(200))


def test_requested_only_where_we_steer_and_control_the_speed_ourselves():
  hda2, camera, seen = HyundaiFlags.CANFD_HDA2, HyundaiFlags.CAMERA_SCC, HyundaiExtFlags.RADAR_GROUP1
  for flags, ext, long, expected in ((hda2, 0, True, True), (hda2, 0, False, False), (0, seen, True, False),
                                     (hda2 | camera, 0, True, False), (hda2 | camera, seen, True, True), (hda2 | camera, seen, False, False)):
    assert adi.requested(SimpleNamespace(flags=flags, extFlags=ext, openpilotLongitudinalControl=long)) is expected
