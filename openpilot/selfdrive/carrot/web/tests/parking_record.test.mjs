import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {STEPS,results,view} from '../parking-record.js';

const on={active:true,onroad:true,logging:true,pictures:9,speed:0,seconds:70,route:'r--a',first:2,last:4,marks:[]};
test('steps match the device',()=>{
  const py=readFileSync(new URL('../../parking_record.py',import.meta.url),'utf8').match(/^STEPS = \((.*)\)$/m)[1];
  assert.deepEqual(STEPS.map(s=>s[0]),py.split(',').map(s=>s.trim().replaceAll("'",'')));
});
test('nothing can be pressed while the car moves or nothing is logged',()=>{
  assert.equal(view(on).keys,true);assert.equal(view({...on,speed:-.6}).keys,false);assert.equal(view({...on,speed:.6}).ready,false);
  assert.equal(view({...on,logging:false}).keys,false);assert.equal(view(null).ready,false);assert.equal(view({...on,active:false,onroad:false}).ready,false);
});
test('files are listed after the end, the last result counts',()=>{
  assert.deepEqual(view(on).files,[]);assert.deepEqual(view({...on,active:false}).files,['r--a--2','r--a--3','r--a--4']);
  assert.deepEqual(results([{step:'box',result:'running'},{step:'box',result:'done'}]),{box:'done'});
});
