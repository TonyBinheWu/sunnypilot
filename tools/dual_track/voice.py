"""Explicit, time-limited duplex voice session for a development workstation. No vehicle APIs."""
import argparse
import asyncio
import base64
from collections import deque
import json
import os
import threading
import time

RATE = 24000
BLOCK = 480
MODEL = 'gpt-realtime-2.1'
ENDPOINT = 'wss://api.openai.com/v1/realtime?model=' + MODEL


def configuration():
  pcm = {'type': 'audio/pcm', 'rate': RATE}
  return {'type': 'session.update', 'session': {
    'type': 'realtime', 'model': MODEL, 'output_modalities': ['audio'], 'tools': [],
    'audio': {'input': {'format': pcm, 'turn_detection': {'type': 'semantic_vad', 'interrupt_response': True}},
              'output': {'format': pcm, 'voice': 'marin'}},
    'instructions': '以台灣口語繁體中文簡短回覆。僅供停車後的使用說明。你沒有即時路況、感測器或設定權限。' +
                    '不得聲稱已設定、控制或看到車輛，不得提供路口通行或即時操駕指示。'}}


class Audio:
  def __init__(self):
    self.lock = threading.Lock()
    self.mic = deque(maxlen=10)
    self.pending = bytearray()
    self.dropped = deque(maxlen=32)
    self.item = None
    self.played = 0
    self.done = False
    self.failed = False

  def callback(self, indata, outdata, frames, times, status):
    """PortAudio callback. No network, disk, blocking locks or unbounded queues."""
    outdata[:] = bytes(len(outdata))
    if status or frames != BLOCK or not self.lock.acquire(blocking=False):
      self.failed = True
      return
    try:
      if len(self.mic) == self.mic.maxlen:
        self.failed = True
        return
      self.mic.append(bytes(indata))
      n = min(len(outdata), len(self.pending))
      if n:
        outdata[:n] = self.pending[:n]
        del self.pending[:n]
        self.played += n // 2
    finally:
      self.lock.release()

  def capture(self):
    with self.lock:
      if self.failed:
        raise RuntimeError('audio input or playback overrun')
      return self.mic.popleft() if self.mic else None

  def handle(self, event):
    kind = event['type']
    if kind == 'error':
      raise RuntimeError('realtime session rejected')
    if kind not in ('response.output_audio.delta', 'response.output_audio.done', 'input_audio_buffer.speech_started'):
      return None
    data = b''
    if kind == 'response.output_audio.delta':
      data = base64.b64decode(event['delta'], validate=True)
      if not data or len(data) % 2:
        raise ValueError('invalid audio packet')
    with self.lock:
      if kind == 'input_audio_buffer.speech_started':
        if self.item is None:
          return None
        key = self.item
        self.dropped.append(key)
        truncate = not self.done or bool(self.pending)
        self.pending.clear()
        self.item = None
        if truncate:
          return {'type': 'conversation.item.truncate', 'item_id': key[0], 'content_index': key[1],
                  'audio_end_ms': self.played * 1000 // RATE}
        return None
      key = event['item_id'], event['content_index']
      if type(key[0]) is not str or not key[0] or type(key[1]) is not int or key[1] < 0:
        raise ValueError('invalid content reference')
      if key in self.dropped:
        return None
      if kind == 'response.output_audio.done':
        if key == self.item:
          self.done = True
        return None
      if self.item != key:
        if self.pending:
          raise ValueError('overlapping responses')
        self.item, self.played, self.done = key, 0, False
      if self.done or len(self.pending) + len(data) > 6 * RATE * 2:
        raise ValueError('invalid or oversized response')
      self.pending.extend(data)
    return None


async def exchange(ws, stream, seconds):
  async def expect(kind):
    packet = json.loads(await asyncio.wait_for(ws.recv(), 8))
    if packet.get('type') != kind:
      raise RuntimeError('unexpected session handshake')
    return packet['session']

  await expect('session.created')
  await ws.send(json.dumps(configuration()))
  session = await expect('session.updated')
  if session.get('tools') or session.get('type') != 'realtime':
    raise RuntimeError('unexpected tool permissions')
  for direction in ('input', 'output'):
    fmt = session['audio'][direction]['format']
    if fmt.get('rate') != RATE or fmt.get('type') != 'audio/pcm':
      raise RuntimeError('incompatible audio format')
  audio = Audio()

  async def upload():
    while True:
      data = audio.capture()
      if data is None:
        await asyncio.sleep(.005)
      else:
        await asyncio.wait_for(ws.send(json.dumps({'type': 'input_audio_buffer.append',
                                                   'audio': base64.b64encode(data).decode('ascii')})), .25)

  async def download():
    async for message in ws:
      command = audio.handle(json.loads(message))
      if command:
        await asyncio.wait_for(ws.send(json.dumps(command)), .5)

  with stream(samplerate=RATE, channels=1, dtype='int16', blocksize=BLOCK, callback=audio.callback) as device:
    tasks = [asyncio.create_task(upload()), asyncio.create_task(download())]
    try:
      until = time.monotonic() + seconds
      while time.monotonic() < until:
        done, _ = await asyncio.wait(tasks, timeout=min(.1, max(0, until-time.monotonic())), return_when=asyncio.FIRST_COMPLETED)
        if not device.active:
          raise RuntimeError('audio device unavailable')
        if done:
          for task in done:
            task.result()
          break
    finally:
      for task in tasks:
        task.cancel()
      await asyncio.gather(*tasks, return_exceptions=True)


async def start(seconds, *, consent=False):
  if consent is not True or type(seconds) is not int or not 1 <= seconds <= 300:
    raise PermissionError('explicit session consent and a 1–300 second limit required')
  from websockets.asyncio.client import connect
  from sounddevice import RawStream

  class Direct(connect):
    def process_redirect(self, exc):
      return exc

  headers = {'Authorization': 'Bearer ' + os.environ['OPENAI_API_KEY']}
  async with Direct(ENDPOINT, additional_headers=headers, proxy=None, max_size=512 * 1024, max_queue=4,
                    open_timeout=8, close_timeout=2, ping_interval=10, ping_timeout=5) as ws:
    await exchange(ws, RawStream, seconds)


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--share-microphone', action='store_true', required=True)
  parser.add_argument('--seconds', type=int, default=60)
  args = parser.parse_args()
  asyncio.run(start(args.seconds, consent=args.share_microphone))
