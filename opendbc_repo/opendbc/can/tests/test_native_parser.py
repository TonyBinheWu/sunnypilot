"""The compiled receiver has to leave exactly what the Python one leaves, also after damaged, short and repeated frames."""
import random

import pytest

from opendbc.can import CANPacker, CANParser, native
from opendbc.car.hyundai import hyundaicanfd

pytestmark = pytest.mark.skipif(native.update is None, reason="compiled module not built")
DBCS = ("hyundai_canfd_generated", "hyundai_kia_generic", "hyundai_canfd_corner_radar_235_generated", "toyota_adas", "toyota_2017_ref_pt",
        "acura_ilx_2016_nidec", "tesla_model3_party", "comma_body", "fca_giorgio", "gm_global_a_object", "pedal_interceptor", "ESR")


def state_of(parser):
  states = {a: (s.vals, s.all_vals, list(s.timestamps), s.counter, s.counter_fail, s.frequency, s.timeout_threshold, s.last_warning_log_nanos)
            for a, s in parser.message_states.items()}
  return (dict(parser.vl), {k: dict(v) for k, v in parser.vl_all.items()}, parser.ts_nanos, parser.dat, states, parser.seen_addresses,
          parser.last_nonempty_nanos, parser._last_update_nanos, sorted(map(repr, parser._updated_lists)))


@pytest.mark.parametrize("dbc", DBCS)
def test_same_as_python(monkeypatch, dbc):
  rng = random.Random(dbc)
  packer = CANPacker(dbc)
  messages = [m for m in packer.dbc.msgs.values() if m.sigs and 0 < m.size <= 64][:120]
  wanted = [(m.address, rng.choice((0, 50, float("nan")))) for m in messages]
  compiled, python = CANParser(dbc, wanted, 0), CANParser(dbc, wanted, 0)
  for a in compiled.message_states:
    python.message_states[a].first_seen_nanos = compiled.message_states[a].first_seen_nanos
    compiled.message_states[a].ignore_counter = python.message_states[a].ignore_counter = rng.random() < .2
    compiled.message_states[a].ignore_checksum = python.message_states[a].ignore_checksum = rng.random() < .2
  accepted = 0
  for step in range(120):
    batch = []
    for part in range(rng.choice((1, 1, 2, 3))):
      frames = []
      for _ in range(rng.randrange(40)):
        m = rng.choice(messages)
        data = bytearray(packer.pack(m.address, {})) if rng.random() < .5 else bytearray(rng.randbytes(m.size))
        if rng.random() < .05:
          data = data[:rng.randrange(m.size + 1)] if rng.random() < .7 else data + b"\1\2"
        if rng.random() < .05 and data:
          data[rng.randrange(len(data))] ^= 1 << rng.randrange(8)
        frames.append((m.address, bytes(data), rng.choice((0, 0, 0, 0, 1, 128))))
      if rng.random() < .1:
        frames.append((0x7ABCDE, b"\0" * 65, 0))
      batch.append((10**9 + step * 10**7 * (30 if step > 100 else 1) + part, frames))
    compiled.controls_ready = python.controls_ready = step > 5
    one = compiled.update(batch)
    with monkeypatch.context() as m:
      m.setattr(native, "update", None)
      m.setattr(native, "raw_values", None)
      m.setattr(native, "hkg_can_fd_checksum", None)
      two = python.update(batch)
    assert one == two
    accepted += len(one)
    assert state_of(compiled) == state_of(python)
    assert (compiled.can_valid, compiled.bus_timeout) == (python.can_valid, python.bus_timeout)
  assert accepted > 100
  for address, name in ((m.address, m.name) for m in messages):
    assert compiled.vl_all[address] is compiled.vl_all[name] and all(
      compiled.vl_all[address][s] is compiled.message_states[address].all_vals[i]
      for i, s in enumerate(packer.dbc.msgs[address].sigs) if compiled.message_states[address].vals)


def test_checksum():
  rng = random.Random(1)
  for size in (0, 1, 2, 8, 12, 16, 24, 32, 48, 64):
    for _ in range(200):
      address, data = rng.randrange(1 << 29), bytearray(rng.randbytes(size))
      assert native.hkg_can_fd_checksum(address, None, data) == hyundaicanfd._hkg_can_fd_checksum_python(address, None, data)
