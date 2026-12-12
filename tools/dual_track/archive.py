"""Extract a short silent clip locally from a pre-redacted, consented camera recording."""
import argparse
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import tempfile
import uuid

from .event_review import LABELS, review


def extract(source, target, at):
  import av
  tick = Fraction(1, 90000)
  first = last = candidate = None
  best = math.inf
  count = 0
  # A file handle keeps URLs and input format options out of this API.
  with Path(source).open('rb') as handle, av.open(handle, mode='r', format='mov', options={'enable_drefs': '0'}) as movie:
    if len(movie.streams.video) != 1:
      raise ValueError('one video track required')
    stream = movie.streams.video[0]
    if not 0 < stream.width <= 4096 or not 0 < stream.height <= 2160 or stream.width % 2 or stream.height % 2:
      raise ValueError('unsupported camera geometry')
    stream.thread_count = 2
    origin = stream.start_time or 0
    start = max(0., at - 3)
    movie.seek(origin + int(start / stream.time_base), stream=stream, backward=True)
    rate = stream.average_rate or Fraction(20)
    if not 0 < rate <= 120:
      raise ValueError('unsupported frame rate')
    with av.open(str(target / 'clip.mp4'), 'w', format='mp4') as output:
      video = output.add_stream('libx264', rate=rate, options={'crf': '23', 'preset': 'veryfast'})
      video.width, video.height, video.pix_fmt = stream.width, stream.height, 'yuv420p'
      video.codec_context.time_base = tick
      video.codec_context.thread_count = 2
      for index, frame in enumerate(movie.decode(stream)):
        if index > 1800 or frame.pts is None or (frame.width, frame.height) != (stream.width, stream.height):
          raise ValueError('invalid or unbounded video')
        stamp = (frame.pts - origin) * stream.time_base
        if stamp < start:
          continue
        if stamp > at + 3:
          break
        if last is not None and (stamp <= last or stamp - last > .25):
          raise ValueError('non-contiguous capture')
        if first is None:
          first = stamp
        last = stamp
        # Rebuild pixels to avoid copying source metadata, audio, location or SEI.
        clean = av.VideoFrame.from_ndarray(frame.to_ndarray(format='yuv420p'), format='yuv420p')
        clean.pts, clean.time_base = round((stamp - first) / tick), tick
        if abs(float(stamp) - at) < best:
          candidate, best = (stamp, frame.to_image()), abs(float(stamp) - at)
        for packet in video.encode(clean):
          output.mux(packet)
        count += 1
      for packet in video.encode():
        output.mux(packet)
  if count < 2 or best > .125:
    raise ValueError('event not covered by the recording')
  selected, picture = candidate
  picture.thumbnail((640, 384))
  picture.save(target / 'frame.jpg', format='JPEG', quality=78)
  return {'start_s': float(first), 'end_s': float(last), 'frame_s': float(selected), 'frames': count}


def archive(source, directory, at, tag, *, consent=False, share=False):
  if consent is not True:
    raise PermissionError('event archive consent required')
  if tag not in LABELS or type(at) not in (int, float) or not math.isfinite(at) or not 0 <= at <= 86400:
    raise ValueError('invalid event label or time')
  root = Path(directory)
  root.mkdir(mode=0o700, parents=True, exist_ok=True)
  final = root / uuid.uuid4().hex
  with tempfile.TemporaryDirectory(dir=root) as scratch:
    target = Path(scratch)
    metadata = extract(source, target, at)
    metadata.update(tag=tag, reviewed=False, silent=True, event_s=at)
    if share is True:
      metadata.update(suggested_tag=review(jpeg=target / 'frame.jpg', consent=True), reviewed=True)
    hashes = {}
    for name in ('clip.mp4', 'frame.jpg'):
      with (target / name).open('rb') as f:
        hashes[name] = hashlib.file_digest(f, 'sha256').hexdigest()
    (target / 'event.json').write_text(json.dumps(dict(metadata, sha256=hashes)), encoding='utf8')
    target.rename(final)
  return final


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('source', type=Path)
  parser.add_argument('directory', type=Path)
  parser.add_argument('--at', type=float, required=True)
  parser.add_argument('--tag', choices=tuple(LABELS), required=True)
  parser.add_argument('--archive-this-event', action='store_true', required=True)
  parser.add_argument('--share-keyframe', action='store_true')
  args = parser.parse_args()
  print(archive(args.source, args.directory, args.at, args.tag, consent=args.archive_this_event, share=args.share_keyframe).name)
