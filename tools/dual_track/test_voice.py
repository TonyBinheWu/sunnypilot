import asyncio
import base64
import json

import pytest

from . import voice


def delta(key='one', data=b'\x01\x02'*960):
  return {'type': 'response.output_audio.delta', 'item_id': key, 'content_index': 0,
          'delta': base64.b64encode(data).decode('ascii')}


def test_barge_in_discards_old_chunks_and_truncates_played_samples():
  audio = voice.Audio()
  audio.handle(delta())
  out = bytearray(960)
  audio.callback(bytes(960), out, 480, None, None)
  assert out == b'\x01\x02'*480
  assert audio.handle({'type': 'input_audio_buffer.speech_started'}) == {
    'type': 'conversation.item.truncate', 'item_id': 'one', 'content_index': 0, 'audio_end_ms': 20}
  audio.handle(delta())
  audio.callback(bytes(960), out, 480, None, None)
  assert not any(out)
  audio.handle(delta('two'))
  assert len(audio.pending) == 1920


def test_queue_and_pcm_bounds():
  audio = voice.Audio()
  for data in (b'a', b'', bytes(300000)):
    with pytest.raises(ValueError):
      audio.handle(delta(data=data))
  for _ in range(11):
    audio.callback(bytes(960), bytearray(960), 480, None, None)
  with pytest.raises(RuntimeError):
    audio.capture()
  assert len(audio.mic) == 10


def test_consent_required_before_audio_or_network():
  for seconds, consent in ((60, False), (301, True), (0, True)):
    with pytest.raises(PermissionError):
      asyncio.run(voice.start(seconds, consent=consent))


def test_stream_opens_only_after_verified_session_and_releases_on_disconnect():
  sent, lifecycle = [], []

  class Socket:
    async def recv(self):
      return json.dumps({'type': 'session.updated' if sent else 'session.created', 'session': voice.configuration()['session']})

    async def send(self, msg):
      sent.append(json.loads(msg))

    async def __aiter__(self):
      yield json.dumps(delta())
      await asyncio.sleep(.02)
      yield json.dumps({'type': 'input_audio_buffer.speech_started'})

  class Stream:
    active = True
    def __init__(self, **args):
      assert len(sent) == 1 and not sent[0]['session']['tools']
      self.callback = args['callback']

    def __enter__(self):
      lifecycle.append('open')
      self.callback(bytes(960), bytearray(960), 480, None, None)
      return self

    def __exit__(self, *_):
      lifecycle.append('closed')

  asyncio.run(voice.exchange(Socket(), Stream, 1))
  assert lifecycle == ['open', 'closed']
  assert [s['type'] for s in sent] == ['session.update', 'input_audio_buffer.append', 'conversation.item.truncate']
