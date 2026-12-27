import test from 'node:test';
import assert from 'node:assert/strict';
import {createAppUpdate,parkedNow} from '../src/features/cab/app_update.js';

function screen({app=true,ownUpdate=false}={}){
  const m=new Map();
  return {document:{getElementById:id=>app&&id==='carrot-cockpit-viewport'?{selfUpdate:ownUpdate||undefined}:null},
    localStorage:{getItem:k=>m.get(k)??null,setItem:(k,v)=>m.set(k,v)}};
}
test('only the earlier app is asked, once a day and never on the road',()=>{
  let t=1e12;const old=screen(),clock=()=>t;
  const ask=createAppUpdate(old,clock);
  assert.equal(ask.due(false),false);assert.equal(ask.due(true),true);
  ask.later();assert.equal(ask.due(true),false);
  t+=864e5-1;assert.equal(createAppUpdate(old,clock).due(true),false);
  t+=1;assert.equal(createAppUpdate(old,clock).due(true),true);
  assert.equal(createAppUpdate(screen({app:false}),clock).due(true),false,'a browser');
  assert.equal(createAppUpdate(screen({ownUpdate:true}),clock).due(true),false,'0.8.8 asks by itself');
});
test('parked needs P and standstill, or a car that is off',()=>{
  assert.equal(parkedNow({vEgo:0,gearShifter:'park'},{started:true}),true);
  assert.equal(parkedNow({vEgo:0,gearShifter:'drive'},{started:true}),false,'waiting at a light');
  assert.equal(parkedNow({vEgo:5,gearShifter:'park'},null),false);
  assert.equal(parkedNow({gearShifter:'park'},null),false);
  assert.equal(parkedNow(null,{started:false}),true);assert.equal(parkedNow(null,null),false);assert.equal(parkedNow(null,{started:true}),false);
});
