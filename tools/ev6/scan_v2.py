"""Offline EV6 V2 scan export. Pass ordered rlogs from a single drive, redirect stdout to CSV."""
import csv
import sys
from pathlib import Path

BASES = (0x270, 0x288)
OFFSETS = (3, 8, 12, 16, 20, 24, 28)


def samples(address, data):
  base = next((b for b in BASES if b <= address < b + 8), None)
  if base is None or len(data) != 32:
    return
  for i, pos in enumerate(OFFSETS):
    raw = int.from_bytes(data[pos:pos+2], "little")
    yield 7 * (address - base) + i, raw, raw / 100 if 0 < raw < 8000 else None, data[pos+2], data[pos+3]


def check_dbc():
  path = Path(__file__).resolve().parents[2] / "openpilot/system/manager/ev6_research/ev6_scan_v2.dbc"
  messages = path.read_text().split("BO_ ")[1:]
  assert len(messages) == 16
  for msg, addr in zip(messages, (b+i for b in BASES for i in range(8)), strict=True):
    assert msg.startswith(f"{addr} EXP_SCAN_{addr:X}: 32 ")
    for (slot, _, _, _, _), pos in zip(samples(addr, bytes(32)), OFFSETS, strict=True):
      for key, offset, bits, factor in (("RANGE_EST", 0, 16, "0.01"), ("CODE", 16, 8, "1"), ("FLAG", 24, 8, "1")):
        assert f"SG_ {key}_{slot:02} : {8*pos+offset}|{bits}@1+ ({factor},0)" in msg


if __name__ == "__main__":
  check_dbc()
  if len(sys.argv) > 1:
    from openpilot.tools.lib.logreader import LogReader
    writer = csv.writer(sys.stdout)
    writer.writerow("mono_ns can_id slot raw range_est_m code flag".split())
    for path in sys.argv[1:]:
      for event in LogReader(path):
        if event.which() == "can" and event.valid:
          for frame in event.can:
            if frame.src == 1:
              for row in samples(frame.address, frame.dat):
                writer.writerow((event.logMonoTime, hex(frame.address), *row))
