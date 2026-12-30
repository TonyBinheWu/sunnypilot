import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createBesideZones,createSlotView,readSlot} from '../src/features/cockpit/lane_slot.js';
import {createSqueeze} from '../src/features/cockpit/squeeze.js';
import {markQuads} from '../src/features/cockpit/motion_marks.js';

const slot=(more={})=>({side:'left',phase:'offer',ahead:0,right:-3.4,heading:0,lane:[[-8,-1.7,-5.1],[10,-1.7,-5.1],[45,-1.7,-5.1]],...more});

test('only a complete place is drawn',()=>{
  assert.ok(readSlot(slot()));
  for(const bad of [null,{},slot({side:'up'}),slot({phase:'x'}),slot({ahead:NaN}),slot({lane:[]}),slot({lane:[[1,2]]}),slot({right:30})])assert.equal(readSlot(bad),null);
});

test('the place fades, glides and does not jump to the other side',()=>{
  const view=createSlotView();let now;
  for(let i=0;i<10;i++)now=view.update(slot(),.05);
  assert.equal(now.level,1);now=view.update(slot({ahead:5}),.05);assert.ok(now.ahead>0&&now.ahead<2);
  assert.equal(view.update(slot({side:'right',right:3.4}),.05).side,'left');
  for(let i=0;i<20;i++)now=view.update(slot({side:'right',right:3.4}),.05);
  assert.equal(now.side,'right');for(let i=0;i<10;i++)now=view.update(null,.05);assert.equal(now,null);
});

test('its marks are finite in every phase',()=>{
  for(const phase of ['offer','go','wait'])for(const night of [true,false]){
    const quads=markQuads({slot:{...slot({phase}),x:2.4,level:1},night});
    assert.ok(quads.length>30&&quads.every(([c,rgb,a])=>c.length===4&&c.flat().every(Number.isFinite)&&rgb.length===3&&a>0&&a<=1));
  }
});

test('close vehicles press like on the C3X and C4',()=>{
  const own={rear:-2.35,front:2.35,width:.94},source=readFileSync(new URL('../../../ui/onroad/scene_squeeze.py',import.meta.url),'utf8');
  const [keep]=/KEEP = ([.\d]+)/.exec(source).slice(1).map(Number),[push]=/PUSH, NUDGE = ([.\d]+)/.exec(source).slice(1).map(Number);
  const settle=bodies=>{const s=createSqueeze();let y;for(let i=0;i<60;i++)y=s.update(bodies,own,.05);return [s.now,y];};
  let [now,places]=settle([{x:1,y:3.4,half:2.3,width:.9},{x:20,y:0,half:2.3,width:.9}]);
  assert.deepEqual(places,[3.4,0]);assert.ok(Math.abs(now.side)+now.slim<1e-3);
  for(const side of [-1,1])for(const y of [2.4,2,1.5]){
    [now,places]=settle([{x:1,y:side*y,half:2.3,width:.9}]);
    assert.ok(side*now.side<0&&Math.abs(now.side)<=push&&now.slim>0);
    assert.ok(side*(places[0]-now.side)>=own.width*(1-now.slim)+.9+keep-1e-6);
  }
});

test('an occupied blind spot without a measured vehicle marks the place, like on the C3X and C4',()=>{
  const source=readFileSync(new URL('../../../ui/beside_zone.py',import.meta.url),'utf8'),own=readFileSync(new URL('../src/features/cockpit/lane_slot.js',import.meta.url),'utf8');
  const py=name=>new RegExp(`^${name} = ([^#\\n]+?)\\s*(#|$)`,'m').exec(source)[1].split(',').map(Number);
  const js=(name,list)=>new RegExp(list?`${name}=\\[([^\\]]+)\\]`:`${name}=(-?[.\\d]+)`).exec(own)[1].split(',').map(Number);
  for(const name of ['AREA','SIDE'])assert.deepEqual(js(name,true),py(name));
  for(const name of ['FADE','STAY'])assert.deepEqual(js(name),py(name));
  assert.deepEqual(js('ZONE_AT'),py('MIDDLE'));
  const zones=createBesideZones(),run=(car,list,seconds)=>{let r;for(let i=0;i<Math.round(seconds/.05);i++)r=zones.update(car,list,.05);return r;},near={leftBlindspot:true};
  assert.deepEqual(run(near,[],1).map(z=>[z.side,z.level]),[['left',1]]);
  assert.equal(run(near,[{x:-4,y:-3.4}],.5).length,0);assert.equal(run(near,[],.5).length,0);
  assert.equal(run(near,[{x:20,y:-3.4},{x:-4,y:0}],1)[0].level,1);assert.equal(run(null,[],1).length,0);
  const quads=markQuads({zones:[{side:'left',x:-3,y:-3.4,level:1}]});
  assert.ok(quads.length>=6&&quads.every(([c,rgb,a])=>c.length===4&&c.flat().every(Number.isFinite)&&a>0&&a<1));
});
