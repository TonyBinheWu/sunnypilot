import assert from 'node:assert/strict';
import test from 'node:test';
import {GPU_ICON,gpuIconBox,gpuIconSize,latestSender} from '../src/shared/web/gpu_icon.js';

test('sizes are limited and stepped',()=>{
  assert.deepEqual([undefined,'x',0,20,104,'150',999].map(gpuIconSize),[100,100,100,60,100,150,220]);
});

test('the sign stays on both screens at every size and keeps its corner',()=>{
  for(const device of ['mici','tizi',undefined]){
    const corner=gpuIconBox(device,100);
    for(let size=GPU_ICON.min;size<=GPU_ICON.max;size+=GPU_ICON.step){
      const at=gpuIconBox(device,size);
      assert.ok(at.x>=0&&at.y>=0&&at.x+at.w<=at.width&&at.y+at.h<at.height/2,`${device} ${size}`);
      assert.ok(Math.abs(at.x+at.w-corner.x-corner.w)<1e-6&&at.y===corner.y);
    }
  }
});

test('dragging sends the first and the newest size, never two at once',async()=>{
  const sent=[],results=[];let release;
  const send=latestSender(value=>{sent.push(value);return new Promise((resolve,reject)=>{release={resolve,reject};});},ok=>results.push(ok));
  const done=send(110);send(120);send(130);
  assert.deepEqual(sent,[110]);
  release.resolve();await new Promise(r=>setTimeout(r));
  assert.deepEqual(sent,[110,130]);
  release.resolve();await done;
  assert.deepEqual(results,[true]);
  const failed=send(140);release.reject(Error('offline'));await failed;
  assert.deepEqual(results,[true,false]);
});
