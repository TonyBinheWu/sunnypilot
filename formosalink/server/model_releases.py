"""Read-only, explicitly assigned QA candidates. There is no installation or signing endpoint."""
import base64
from pathlib import Path
import json

from cryptography.exceptions import InvalidSignature
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from openpilot.sunnypilot.formosalink.model_package import NAMES, member, signed_pair, small
from openpilot.sunnypilot.formosalink.protocol import verify


def candidate(directory, device, payload):
  root = (Path(directory) / 'model-releases').resolve(strict=True)
  approved = json.loads(small(root, 'approved.json', 65536))
  generation = approved['generation']
  role = approved['devices'][device]
  if type(generation) is not int or not 0 < generation < 2**63 or role not in NAMES:
    raise ValueError('invalid assignment')
  folder = (root / str(generation)).resolve(strict=True)
  if folder.parent != root or folder.name != str(generation):
    raise ValueError('unexpected generation directory')
  raw, signature = small(folder, 'pair.json', 8192), small(folder, 'pair.sig', 64)
  pair = signed_pair(raw, signature, small(root, 'trusted.pub', 32), generation - 1)
  if generation != pair['generation']:
    raise ValueError('release mismatch')
  files = {name: member(folder, pair[name]['file']) for name in NAMES}
  if any(files[name].stat().st_size != pair[name]['bytes'] for name in NAMES):
    raise ValueError('incomplete release')
  if payload == {'request': 'manifest'}:
    return {'role': role, 'pair': pair, 'signature': base64.b64encode(signature).decode('ascii')}
  entry = pair[role]
  if (type(payload.get('generation')) is not int
      or payload != {'request': role, 'generation': generation, 'sha256': entry['sha256']}):
    raise ValueError('invalid assignment')
  return FileResponse(files[role], media_type='application/octet-stream', filename=entry['file'])


def register(app, directory, store, limiter, rate):
  @app.post('/api/v1/agent/model-candidate')
  async def model_candidate(request: Request):
    rate(request, 'model-candidate', 60)
    try:
      if 'range' in request.headers:
        raise ValueError('complete candidates only')
      envelope = await request.json()
      row = await run_in_threadpool(store.get, envelope['device_id'])
      if not row or row['state'] != 'paired':
        raise ValueError('device unavailable')
      verified = verify(envelope, row['public_key'], 'model-candidate')
      limiter.check('candidate:' + row['id'], 6)
      await run_in_threadpool(store.consume_nonce, row['id'], verified['nonce'])
      return await run_in_threadpool(candidate, directory, row['id'], verified['payload'])
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, InvalidSignature, OSError) as exc:
      raise HTTPException(403, 'candidate unavailable') from exc
