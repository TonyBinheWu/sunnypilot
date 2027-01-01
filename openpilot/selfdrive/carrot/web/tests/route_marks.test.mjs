import test from 'node:test';
import assert from 'node:assert/strict';
import * as T from 'three';
import {createRouteMarks} from '../src/features/cockpit/route_marks.js';

const texts=[],context=new Proxy({fillText:t=>texts.push(t)},{get:(o,k)=>k in o?o[k]:()=>{},set:()=>true});
const marks=()=>createRouteMarks(T,{createElement:()=>({getContext:()=>context})});
const along=Array.from({length:81},(_,i)=>i*2),route=side=>({x:along.map(s=>Math.min(s,60)),y:along.map(s=>Math.max(0,s-60)*(side==='left'?-1:1)),along,turn:60,side,sign:{name:'中山路',far:'60 m'}});

test('arrows stand at the turn on the side it goes to, and come closer as we drive',()=>{
  const m=marks(),[...arrows]=m.group.children.slice(0,6),plate=m.group.children[6];
  assert.equal(m.update(route('right')),true);
  assert.ok(arrows.every(a=>a.visible&&a.position.y>0&&a.scale.y>0));assert.ok(Math.abs(arrows[0].position.x-60)<1);
  assert.ok(plate.visible&&plate.position.y>0);m.update(route('right'),10);assert.ok(Math.abs(arrows[0].position.x-50)<1);
  m.update(route('left'));assert.ok(arrows.every(a=>a.position.y<0&&a.scale.y<0));
  m.dispose();
});
test('far away there is only the plate, and nothing without a turn',()=>{
  const m=marks(),arrows=m.group.children.slice(0,6),plate=m.group.children[6];texts.length=0;
  assert.equal(m.update({side:'right',sign:{name:'林口',far:'1.2 km'}}),true);
  assert.ok(plate.visible&&arrows.every(a=>!a.visible));assert.deepEqual(texts,['林口','1.2 km']);
  m.update({side:'right',sign:{name:'林口',far:'1.2 km'}});assert.equal(texts.length,2); // written once
  for(const none of [null,{side:'',sign:null,along,x:along,y:along,turn:null}]){assert.equal(m.update(none),false);assert.ok(!plate.visible);}
});
test('an arrow points to the side, seen from behind',()=>{
  const m=marks(),p=m.group.children[0].children[0].geometry.attributes.position;let tip=0;
  for(let i=0;i<p.count;i++){assert.ok(Math.abs(p.getX(i))<1e-6);if(p.getY(i)>p.getY(tip))tip=i;}
  assert.ok(Math.abs(p.getZ(tip))<1e-6&&p.getY(tip)>.7);
});
