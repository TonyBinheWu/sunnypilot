from openpilot.selfdrive.ui.camera_sign import HOLD, CameraSign, Confirm, write


def test_a_sign_counts_after_three_equal_readings():
  confirm = Confirm()
  assert [confirm.update(v, t) for v, t in ((50, 0.), (None, .2), (50, .4), (60, .6), (50, .8), (50, 1.), (50, 1.2))] == [None] * 6 + [50]


def test_old_readings_do_not_count():
  confirm = Confirm()
  assert [confirm.update(80, t) for t in (0., 1.9, 4., 5., 5.5)] == [None, None, None, None, 80]


def test_displays_hold_a_sign_for_a_while(tmp_path):
  path = tmp_path / 'sign.json'
  sign = CameraSign(path)
  assert sign.read(0.) is None
  write(70, 1., path)
  assert sign.read(.2) is None and sign.read(1.) == 70 and sign.read(HOLD) == 70 and sign.read(HOLD + 1.1) is None


def test_damage_and_an_earlier_start_show_nothing(tmp_path):
  path = tmp_path / 'sign.json'
  for text in ('', '{}', '{"kph": 5, "at": 0}', '{"kph": "x", "at": 0}', '[]'):
    path.write_text(text)
    assert CameraSign(path).read(1.) is None
  write(70, 500., path)  # the clock starts again with the device
  assert CameraSign(path).read(3.) is None
