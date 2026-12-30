import assert from 'node:assert/strict';
import test from 'node:test';
import {createRoadFacts,roadHint} from '../src/features/cockpit/road_facts.js';
import {createDrivingIntent} from '../src/features/cockpit/driving_intent.js';

const path={x:[0,50,150],y:[0,0,0]};
const drawn=mesh=>mesh.visible?mesh.geometry.drawRange.count/6:0;

test('walls of a bridge and zebra crossings are drawn only where they are',()=>{
  const facts=createRoadFacts(),[walls,paint]=facts.group.children;
  assert.equal(facts.update(null,path),false);
  assert.equal(facts.update({bridge:[-40,600,1,-7,7],zebras:[],sides:[-7,7]},path),true);
  assert.equal(drawn(walls),2*3*22);assert.equal(drawn(paint),0);
  const p=walls.geometry.attributes.position,xs=[],ys=[];for(let i=0;i<walls.geometry.drawRange.count;i++){xs.push(p.getX(i));ys.push(Math.abs(p.getY(i)));}
  assert.ok(Math.min(...xs)>=-16.01&&Math.max(...xs)<=120.01&&Math.min(...ys)>=6.99);
  facts.update({bridge:null,zebras:[30],sides:[-4,4]},path);
  assert.equal(drawn(walls),0);assert.ok(drawn(paint)>=7&&drawn(paint)<=9);
  assert.equal(facts.update({bridge:[-40,600,0,-7,7],zebras:[NaN]},path),false);
  facts.dispose();
});

test('a hint is taken only as the device sends it',()=>{
  assert.deepEqual(roadHint({kind:'exit',distance:900,name:'圓山',lanes:'0012'}),{kind:'exit',distance:900,name:'圓山',limit:null,lanes:'0012'});
  assert.equal(roadHint({kind:'exit',distance:900,name:'圓山',lanes:'<b>'}).lanes,'');
  assert.equal(roadHint({kind:'camera',distance:300,limit:60}).limit,60);
  assert.equal(roadHint({kind:'constructor',distance:3}),null);assert.equal(roadHint(null),null);assert.equal(roadHint({kind:'rail'}),null);
});

test('what the map tells comes nearer between two answers',async()=>{
  let now=1000;
  const feed=createDrivingIntent(async()=>({ok:true,json:async()=>({speedKph:36,mapFacts:{hint:{kind:'rail',distance:100},zebras:[50],limit:90,sides:[-6,6],bridge:[-5,200,1,-6,6]}})}),()=>now);
  assert.equal(feed.facts(),null);
  feed.update(true);for(let i=0;i<6;i++)await new Promise(r=>setImmediate(r));
  now+=1000;const facts=feed.facts();
  assert.equal(facts.hint.distance,90);assert.deepEqual(facts.zebras,[40]);assert.deepEqual(facts.bridge,[-15,190,1,-6,6]);assert.equal(facts.limit,90);
  now+=2000;assert.equal(feed.facts(),null);
});
