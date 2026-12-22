"""Generate the passive EV6 scan DBC or export provisional scan-frame positions."""
import argparse
import csv
from pathlib import Path
import sys

from openpilot.system.manager.ev6_research.radar_interface import BASES, OFFSETS, SIDES, scan_v2
from openpilot.system.manager.ev6_research.sector_geometry import PITCH_M, SPLIT, STEP_DEG, project_sector


def generate():
  """Preserve raw bits. Nonlinear projection belongs outside the DBC."""
  status = Path(__file__).resolve().parents[2] / "openpilot/system/manager/ev6_research/ev6_rear_status.dbc"
  messages, notes = status.read_text().split("CM_ ", 1)
  messages = messages.replace("EV6 rear status monitor", "EV6 experimental scan V3")
  out = [messages.rstrip()]
  comments = ["CM_ " + notes.rstrip()]
  for side, base in zip("LR", BASES, strict=True):
    for group in range(8):
      address = base+group
      out.append(f'\nBO_ {address} EXP_SCAN_{side}_{address:X}: 32 XXX')
      for j, offset in enumerate(OFFSETS, group*7):
        pos = offset*8
        kind = "Y_MAG_EST" if j < SPLIT else "RANGE_EST"
        name = f"{kind}_{j:02}"
        out.extend([f' SG_ {name} : {pos}|16@1+ (0.01,0) [0|655.35] "m" MONITOR',
                    f' SG_ CODE_{j:02} : {pos+16}|8@1+ (1,0) [0|255] "" MONITOR',
                    f' SG_ FLAG_{j:02} : {pos+24}|8@1+ (1,0) [0|255] "" MONITOR'])
        centre = j + .5 - SPLIT
        description = (f"Side strip X={centre*PITCH_M:.2f} m, lateral magnitude" if j < SPLIT else
                       f"Fan {centre*STEP_DEG:.2f} deg from lateral toward forward, radial range")
        comments.append(f'CM_ SG_ {address} {name} "{description}. Estimated scan frame. Skip raw 0, raw >=8000 or CODE 13.";')
  return "\n".join(out + [""] + comments) + "\n"


def positions(addr, data):
  if addr not in SIDES or len(data) != 32:
    return
  side = SIDES[addr]
  base = BASES[0 if side == "L" else 1]
  for slot, (raw, code, flag) in enumerate(scan_v2(data), 7*(addr-base)):
    point = project_sector(side, slot, raw)
    if code != 13 and point is not None:
      yield side, slot, raw, code, flag, round(point[0], 3), round(point[1], 3)


if __name__ == "__main__":
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--dbc", action="store_true")
  parser.add_argument("logs", nargs="*")
  args = parser.parse_args()
  if args.dbc and not args.logs:
    sys.stdout.write(generate())
  elif args.logs and not args.dbc:
    from openpilot.tools.lib.logreader import LogReader
    writer = csv.writer(sys.stdout)
    writer.writerow("mono_ns can_id side slot raw code flag scan_x_est_m scan_y_est_m".split())
    for path in args.logs:
      for event in LogReader(path):
        if event.valid and event.which() == "can":
          for frame in event.can:
            if frame.src == 1 and frame.address in SIDES:
              for row in positions(frame.address, bytes(frame.dat)):
                writer.writerow((event.logMonoTime, hex(frame.address), *row))
  else:
    parser.error("Choose --dbc or one or more rlog paths")
