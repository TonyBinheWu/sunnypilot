#!/usr/bin/env python3
"""Lists the moments that a drive has marked for labelling, with the picture that belongs to each.

Usage: python -m tools.model_training.list_label_moments <rlog> [<rlog> ...]
One JSON line per moment: file, seconds from the start of the log, frame of the road camera, what disagreed and where. See
openpilot/selfdrive/navigation/label_moments.py. Seconds and frame are those of the entry, the disagreement began up to two seconds before.
"""
import json
import sys


def moments(messages):
  start = frame = None
  for event in messages:
    which = event.which()
    start = event.logMonoTime if start is None else start
    if which in ('roadCameraState', 'narrowRoadCameraState'):
      frame = getattr(event, which).frameId
    elif which == 'logMessage' and 'label_moment' in event.logMessage:
      try:
        row = json.loads(event.logMessage)['msg']
      except (ValueError, KeyError, TypeError):
        continue
      if isinstance(row, dict) and row.pop('event', None) == 'label_moment':
        yield {'seconds': round((event.logMonoTime - start) * 1e-9, 2), 'frame': frame, **row}


def main(paths):
  from openpilot.tools.lib.logreader import LogReader
  for path in paths:
    for row in moments(LogReader(path)):
      print(json.dumps({'file': path, **row}, ensure_ascii=False))


if __name__ == '__main__':
  main(sys.argv[1:])
