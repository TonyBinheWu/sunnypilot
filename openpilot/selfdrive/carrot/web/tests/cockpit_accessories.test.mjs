import assert from 'node:assert/strict';
import test from 'node:test';
import {dockCorner,createEnergySegment} from '../src/features/cockpit/accessories.js';
import {audioPlaylist} from '../src/features/cockpit/local_media.js';
import {inspectorCamera} from '../src/features/cockpit/vehicle_inspector.js';

test('floating cards snap to all four map corners within the actual map viewport',()=>{
  const bounds={left:920,top:80,width:1040,height:560};
  assert.deepEqual([[1000,100],[1900,120],[1800,600],[940,580]].map(([x,y])=>dockCorner(x,y,bounds)),
    ['top-left','top-right','bottom-right','bottom-left']);
});
test('energy observations require consecutive telemetry and never count repeated frames twice',()=>{
  const observe=createEnergySegment();
  const car={vEgo:20};
  assert.equal(observe(car,null,0),null);
  assert.deepEqual(observe(car,80,0),{percent:80,km:0,delta:0});
  assert.deepEqual(observe(car,79,1000),{percent:79,km:.02,delta:-1});
  assert.deepEqual(observe(car,79,1000),{percent:79,km:.02,delta:-1});
  assert.deepEqual(observe(car,77,4000),{percent:77,km:0,delta:0});
  assert.equal(observe(null,77,4400),null);
  assert.deepEqual(observe(car,0,4700),{percent:0,km:0,delta:0});
});
test('audio list retains only local audio documents and bounds its length',()=>{
  const good={name:'sample',type:'audio/flac'};
  assert.deepEqual(audioPlaylist([{name:'clip.mp3',type:'video/mp4'},good,{name:'clip.m4a',type:''}]),[good,{name:'clip.m4a',type:''}]);
  assert.equal(audioPlaylist(Array(70).fill(good)).length,32);
});
test('360-degree inspection returns to the same projected points and swaps visible faces at 180 degrees',()=>{
  const project = angle=>inspectorCamera(416,216,angle,.4);
  const pos=[2,.5,1];
  const current=project(.6), again=project(.6+2*Math.PI), opposite=project(.6+Math.PI);
  const [x,y]=current(...pos), [x2,y2]=again(...pos);
  assert.ok(Math.abs(x2-x)<1e-9 && Math.abs(y2-y)<1e-9);
  assert.ok(current.view[0]*opposite.view[0]<0 && current.view[1]*opposite.view[1]<0);
});
