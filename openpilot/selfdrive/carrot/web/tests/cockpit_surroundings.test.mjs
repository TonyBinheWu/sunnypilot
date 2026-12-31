import test from 'node:test';
import assert from 'node:assert/strict';
import {laneSign,readSurroundings,steadyCodes,surroundingQuads} from '../src/features/cockpit/surroundings.js';
import {markQuads} from '../src/features/cockpit/motion_marks.js';

const actor=(more={})=>({x:20,y:0,turn:0,half:2.35,width:.95,line:0,way:0,mark:0,opacity:1,...more});
const xs=[0,20,60],model={laneLines:[-5,-1.7,1.7,5].map(y=>({x:xs,y:xs.map(()=>y)})),laneLineProbs:[.9,.9,.9,.9]};
const good=quads=>quads.every(([c,rgb,a])=>c.length===4&&c.flat().every(Number.isFinite)&&rgb.length===3&&a>0&&a<=1);

test('answers of the device are checked',()=>{
  for(const bad of [null,undefined,3])assert.equal(readSurroundings(bad),null);
  assert.deepEqual(readSurroundings({}),{on:false,marks:[0,0],still:[],lane:null,hold:null});
  const value=readSurroundings({on:true,marks:[10,11],still:[[4,3],[1],['a',2],[NaN,1]],lane:[2,3],hold:{side:'right',why:'coming',at:[-20,5]}});
  assert.deepEqual(value,{on:true,marks:[10,11],still:[[4,3]],lane:[2,3],hold:{side:'right',why:'coming',at:[-20,5]}});
  for(const lane of [[4,3],[1,1],[1,9],[1.5,3],[-1,3],'2'])assert.equal(readSurroundings({lane}).lane,null);
  for(const hold of [{side:'up',why:'solid'},{side:'left',why:'<b>'}])assert.equal(readSurroundings({hold}).hold,null);
});

test('steady paint replaces the raw codes only while both are known',()=>{
  assert.deepEqual(steadyCodes([null,20,10,null],[10,11]),[null,10,11,null]);
  assert.deepEqual(steadyCodes([null,20,10,null],[0,11]),[null,20,10,null]);
  assert.deepEqual(steadyCodes([],[10,11]),[]);assert.deepEqual(steadyCodes([null,20,10,null],undefined),[null,20,10,null]);
});

test('every vehicle covers its place, whom we brake for keeps its own frame',()=>{
  const one=surroundingQuads({actors:[actor()]});
  assert.ok(one.length>20&&good(one));
  assert.equal(surroundingQuads({actors:[actor({mark:1})]}).length,0);
  assert.equal(surroundingQuads({actors:[actor({x:90})]}).length,0);
  const far=Math.max(...one.flatMap(([c])=>c.map(p=>p[0])));assert.ok(far>22.7&&far<23.2);
});

test('what stands is a grey block beside the drawn vehicles',()=>{
  const quads=surroundingQuads({still:[[10,4],[17.6,.2]],actors:[actor({mark:1})]});
  assert.equal(quads.length,3);assert.ok(good(quads)&&quads.every(([,c])=>Math.max(...c)-Math.min(...c)<.1));
});

test('the held side has a line and the way of who comes',()=>{
  const line=surroundingQuads({hold:{side:'right',why:'solid',at:null},model});
  assert.equal(line.length,6);assert.ok(good(line)&&line.every(([c])=>c.every(p=>Math.abs(p[1]-1.7)<.2)));
  const coming=surroundingQuads({hold:{side:'left',why:'coming',at:[-25,5]},model,night:true});
  assert.equal(coming.length,7);assert.ok(coming.at(-1)[0].every(p=>p[1]<-2.3));
  assert.deepEqual(surroundingQuads({hold:{side:'left',why:'solid'},model:null}),[]);
});

test('they are drawn below the other marks',()=>{
  const extra=surroundingQuads({actors:[actor()]});
  assert.deepEqual(markQuads({extra}).slice(0,extra.length),extra);
});

test('the sign of the lanes',()=>{
  const on={on:true,lane:[2,3],hold:{side:'right'}};
  assert.deepEqual(laneSign(on),{own:2,count:3,held:3});assert.deepEqual(laneSign({...on,lane:[3,3]}),{own:3,count:3,held:0});
  assert.deepEqual(laneSign({...on,lane:[0,4]}),{own:0,count:4,held:0});
  assert.equal(laneSign({...on,on:false}),null);assert.equal(laneSign({on:true,lane:null}),null);assert.equal(laneSign(null),null);
});
