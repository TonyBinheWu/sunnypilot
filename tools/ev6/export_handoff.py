"""Export one drive in segment order: python -m tools.ev6.export_handoff .../rlog.zst > handoff.csv"""
import csv
import json
import sys


def export(events, stream):
  rows, stamps = {}, {}
  for event in events:
    if not event.valid or event.which() != "customReservedRawData0":
      continue
    try:
      doc = json.loads(event.customReservedRawData0)
      if isinstance(doc, dict) and doc.get("schema") == "EV6_XY_V1":
        for e in doc.get("handoff_v2", []):
          key = e["t"], e["side"], e.get("id8", e["object_id"])
          if key not in rows or event.logMonoTime >= stamps[key]:
            stamps[key] = event.logMonoTime
            rows[key] = e
    except (TypeError, ValueError, KeyError, AttributeError):
      continue
  fields = "t side object_id entry_x entry_y vx prior_ms range_m slot echo_ms front_m id8 sweep_ok sweep pair_ms pair_bcw pair_trace".split()
  writer = csv.DictWriter(stream, fields, extrasaction="ignore")
  writer.writeheader()
  for key in sorted(rows):
    writer.writerow(rows[key])


if __name__ == "__main__":
  from openpilot.tools.lib.logreader import LogReader
  export((e for path in sys.argv[1:] for e in LogReader(path)), sys.stdout)
