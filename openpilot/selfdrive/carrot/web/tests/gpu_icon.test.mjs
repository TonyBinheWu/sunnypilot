import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {GPU_ICON,ICONS_LINKED,WHEEL_ICON,createGpuIconControl,iconBoxes,iconChange,iconSize,latestSender} from '../src/shared/web/gpu_icon.js';

test('sizes are limited and stepped, with the same limits as on the device',()=>{
  assert.deepEqual([undefined,'x',0,20,104,'150',999].map(v=>iconSize(v)),[100,100,100,60,100,150,220]);
  assert.equal(iconSize(999,WHEEL_ICON),180);
  const device=readFileSync(new URL('../../../ui/gpu_icon.py',import.meta.url),'utf8');
  assert.match(device,new RegExp(`MINIMUM, MAXIMUM = ${GPU_ICON.min}, ${GPU_ICON.max}\\b`));assert.match(device,new RegExp(`WHEEL_MAXIMUM = ${WHEEL_ICON.max}\\b`));
});

test('sign and wheel stay on both screens at every size, keep their corner and never overlap',()=>{
  for(const device of ['mici','tizi',undefined])for(let wheel=60;wheel<=180;wheel+=20)for(let size=GPU_ICON.min;size<=GPU_ICON.max;size+=GPU_ICON.step){
    const at=iconBoxes(device,size,wheel),w=at.wheel;
    assert.ok(at.x>=0&&at.x+at.w<=at.width&&at.y+at.h<at.height/2,`${device} ${size}`);
    assert.ok(w.x>=0&&w.y>=0&&w.x+w.size<=at.width&&w.y+w.size<at.height/2,`${device} wheel ${wheel}`);
    assert.ok(w.x+w.size<=at.x||at.x+at.w<=w.x,`${device} ${size} ${wheel}`);
  }
});

test('linked sizes stay equal, separate ones do not touch each other',()=>{
  assert.deepEqual(iconChange(GPU_ICON,220,true),{[GPU_ICON.key]:180,[WHEEL_ICON.key]:180});
  assert.deepEqual(iconChange(GPU_ICON,220,false),{[GPU_ICON.key]:220});
  assert.deepEqual(iconChange(WHEEL_ICON,150,false),{[WHEEL_ICON.key]:150});
});

test('the control moves both, then one after separating them',async()=>{
  class Node{constructor(tag){this.tag=tag;this.attributes={};this.children=[];this.textContent='';}setAttribute(k,v){this.attributes[k]=String(v);}append(...n){this.children.push(...n);}replaceChildren(...n){this.children=n;}}
  const doc={createElement:t=>new Node(t),createElementNS:(_,t)=>new Node(t)},saved={};
  const labels=Object.fromEntries(['title','wheel','both','together','apart','smaller','larger','reset','saved','failed','note'].map(k=>[k,k]));
  const {element}=createGpuIconControl(doc,{labels,get:k=>saved[k],set:async v=>{Object.assign(saved,v);}});
  const [,modes,gpu,wheel]=element.children,settle=()=>new Promise(r=>setTimeout(r));
  assert.equal(wheel.hidden,true);
  gpu.children[3].onclick();await settle();
  assert.deepEqual(saved,{[GPU_ICON.key]:110,[WHEEL_ICON.key]:110});
  modes.children[1].onclick();await settle();
  assert.equal(saved[ICONS_LINKED],false);assert.equal(wheel.hidden,false);
  wheel.children[3].onclick();await settle();
  assert.deepEqual([saved[GPU_ICON.key],saved[WHEEL_ICON.key]],[110,120]);
  modes.children[0].onclick();await settle();
  assert.deepEqual([saved[GPU_ICON.key],saved[WHEEL_ICON.key],saved[ICONS_LINKED]],[110,110,true]);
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
