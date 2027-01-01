import test from 'node:test';
import assert from 'node:assert/strict';
import {createNearFade,sideLine} from '../src/features/cockpit/reverse_view.js';
import {createDrivingIntent} from '../src/features/cockpit/driving_intent.js';

test('what is close is only told while the answer is new and complete',async()=>{
  const zones=[2,1,0,null,null,null];
  for(const [row,good] of [[[zones,[false,true]],{zones,sides:[false,true]}],[[null,[false,false]],{zones:null,sides:[false,false]}],[[[1,2],[true,false]],{zones:null,sides:[true,false]}],[null,null],[[zones],null]]){
    let now=1000;const feed=createDrivingIntent(async()=>({ok:true,json:async()=>({nearCar:row})}),()=>now);
    feed.update(now);await new Promise(r=>setTimeout(r,5));
    assert.deepEqual(feed.near(),good);now+=900;assert.equal(feed.near(),null);
  }
});

test('it fades in and out, and is nothing at all without an answer',()=>{
  const fade=createNearFade();assert.equal(fade.update(null,.1),null);
  const seen=fade.update({zones:[1,0,0,null,null,null],sides:[false,true]},.1);assert.ok(seen.level>0&&seen.level<1&&seen.sides[1]>0&&seen.sides[0]===0);
  for(let i=0;i<5;i++)fade.update({zones:[1,0,0,null,null,null],sides:[false,true]},.1);
  assert.equal(seen.level,1);assert.ok(fade.update(null,.1).level<1);fade.update(null,.1);fade.update(null,.1);assert.equal(fade.update(null,.1),null);
});

test('the line lies beside the car and never crosses it',()=>{
  for(const side of [-1,1])for(const pair of sideLine(side))for(const [x,y] of pair){assert.ok(Math.abs(x)<2.35);assert.ok(y*side>1.1&&y*side<1.6);}
});
