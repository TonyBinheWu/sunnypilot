import test from 'node:test';
import assert from 'node:assert/strict';
import {createSteadyTracks} from '../src/features/cockpit/steady_tracks.js';
const car=(id,x,y,more={})=>({id,kind:'car',x,y,...more});

test('results five times a second in changing order become smooth ways of the same two cars',()=>{
  const steady=createSteadyTracks(),ways=new Map();
  for(let t=0;t<4000;t+=50){
    const s=Math.floor(t/200)*.2,a=[40-3*s,-3.4],b=[30-3*s,0],order=Math.floor(t/200)%2;
    const rows=[order?a:b,order?b:a].map(([x,y],i)=>car('device:'+i,x,y));
    for(const o of steady(rows,t)){if(!ways.has(o.id))ways.set(o.id,[]);ways.get(o.id).push(o.x);}
  }
  assert.equal(ways.size,2);
  for(const way of ways.values())for(let i=20;i<way.length;i++)assert.ok(Math.abs(way[i]-way[i-1])<.3,`${way[i-1]} -> ${way[i]}`);
});

test('a short gap does not flash, a vehicle that is gone goes',()=>{
  const steady=createSteadyTracks();
  for(let t=0;t<1000;t+=50)steady([car('radar:4',25,0)],t);
  assert.equal(steady([],1050).length,1);assert.equal(steady([],1300).length,1);
  assert.equal(steady([],1500).length,0);
});

test('radar targets and anything near appear at once, a distant glimpse of the camera does not',()=>{
  const first=o=>createSteadyTracks()([o],0).length;
  assert.equal(first(car('radar:9',60,0)),1);assert.equal(first(car('device:0',9,1)),1);assert.equal(first(car('device:0',-8,3,{rearRadar:true})),1);
  assert.equal(first(car('device:0',45,-6)),0);
});

test('one wrong picture does not turn a car into a truck, a lasting one does',()=>{
  const steady=createSteadyTracks();let kind;
  for(let t=0;t<2000;t+=50)[{kind}]=steady([car('radar:1',20,0,{kind:t===1000?'truck':'car'})],t),assert.equal(kind,'car');
  for(let t=2000;t<3000;t+=50)[{kind}]=steady([car('radar:1',20,0,{kind:'truck'})],t);
  assert.equal(kind,'truck');
});

test('a number the radar gives to another vehicle is not dragged across the road, the input stays as it was',()=>{
  const steady=createSteadyTracks(),a=Object.freeze(car('radar:3',60,3));
  for(let t=0;t<500;t+=50)steady([a],t);
  const shown=steady([car('radar:3',15,-3)],500).find(o=>o.sourceId==='radar:3'&&o.x<20);
  assert.equal(shown.x,15);assert.equal(shown.y,-3);
});
