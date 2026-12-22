from decoder import decode, Events
import cantools
from make_dbc import generate

for mode, content in generate():
  db = cantools.database.load_string(content, database_format='dbc', strict=True)
  assert len(db.messages) == 40
  for x in [0, 1, 4095, 4096, 8191, 8192, 16383]:
    data = ((x << 64) | (x << 192)).to_bytes(32,'little')
    vals = db.decode_message(0x180, data)
    for r in decode(1,0x180,data):
      name = 'S'+str(r['slot'])
      value = vals[name+'_X_'+mode]
      if mode=='direction' and vals[name+'_FLAG']:
        value *= -1
      assert abs(value-r[mode+'_m']) < 1e-6
e = Events()
assert not e.update(1,384,dict(quality=1,object_id=1,x_m=1))
assert e.update(30000001,385,dict(quality=1,object_id=1,x_m=0))=='NEAR_ZERO'
assert e.update(1,442,dict(left=1,right=0))=='BCW_CHANGE'
print('OK')

from approach import Approach
import io
import csv
for sign in (-1, 1):
  e = Events()
  for i in range(4):
    label = e.update(i*30_000_000, 384, dict(quality=1, object_id=1, x_m=i*.2, y_m=3*sign, vx_mps=6))
    assert label == (('SIDE_ENTRY_L' if sign > 0 else 'SIDE_ENTRY_R') if i == 2 else '')
out = io.StringIO()
a = Approach(out)
a.observe(dict(mono_ns=0, id='0x1ba', left='1', right='0', event=''))
for i in range(20):
  data = ((100-4*i)<<64).to_bytes(32, 'little')
  a.observe(dict(mono_ns=i*30_000_000, id='0x1b6', slot='1', hex=data.hex(), event=''))
a.observe(dict(mono_ns=600_000_000, id='0x180', event='SIDE_ENTRY_L', object_id=25))
rows = list(csv.DictReader(io.StringIO(out.getvalue())))
assert len(rows)==36 and rows[0]['side_bcw_seen_5s']=='1' and rows[0]['falling_candidate']=='1'
assert rows[-1]['falling_candidate']=='0'
print('Entry and screening checks passed')
