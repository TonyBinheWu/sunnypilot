import test from 'node:test';
import assert from 'node:assert/strict';
import * as T from 'three';
import {brakeDemand,createBrakeStripes,createOverhead,createViewTurn,HOME,STAY,stripeTips} from '../src/features/cockpit/overhead.js';
import {createDimmer,createMotionMarks,markQuads} from '../src/features/cockpit/motion_marks.js';
import {sceneCamera,sceneProjection} from '../src/features/cockpit/scene_camera.js';
import {createSteadyTracks} from '../src/features/cockpit/steady_tracks.js';

const car=(vEgo=0,gearShifter='drive',more={})=>({vEgo,gearShifter,aEgo:0,...more});
const run=(update,seconds,...args)=>{let last;for(let i=0;i<Math.round(seconds*20);i++)last=update(...args);return last;};

test('the view rises while the car waits and returns when it drives',()=>{
  const view=createOverhead(),go=(c,s,o)=>run(()=>view.update(c,.05,o),s);
  assert.equal(go(car(),1.9),0);assert.equal(go(car(),1.6),1);assert.equal(go(null,1),1);
  assert.ok(view.update(car(.5),.05)<1);assert.equal(go(car(4),1.3),0);
  for(const c of [car(0,'park'),car(0,'reverse')])assert.equal(go(c,6),0);
  assert.equal(go(car(),9,{allowed:false}),0);
  view.reset();assert.equal(go(car(),2.1,{reduced:true}),1); // no animation where none is wanted
});

test('from above the road runs straight up and our car stays in the picture on the way',()=>{
  for(const [w,h] of [[1280,720],[800,480],[720,1280]]){
    let last=null;
    for(let k=0;k<=1.0001;k+=.05){
      const p=sceneProjection(w,h,{roadOverview:true,pitch:HOME,distance:10.5,above:k}),at=p(0,0,0);
      assert.ok(at&&Math.abs(at[0]-w/2)<1&&at[1]>h*.5&&at[1]<h*.95,`${w} ${k} ${at}`);
      if(last)assert.ok(Math.abs(at[1]-last)<h*.06);last=at[1];
    }
    const p=sceneProjection(w,h,{roadOverview:true,pitch:HOME,distance:10.5,above:1}),near=p(0,3)[0]-p(0,-3)[0],far=p(12,3)[0]-p(12,-3)[0];
    assert.ok(far/near>.85,`${far/near}`);
    assert.ok(p(9,0)[1]>0&&p(-5,0)[1]<h);
  }
  assert.deepEqual(sceneCamera(1280,720,{roadOverview:true,above:0}),sceneCamera(1280,720,{roadOverview:true}));
});

test('a finger turns the view, a tap does not, and it returns by itself',()=>{
  const turn=createViewTurn();
  turn.down(1,100,100);turn.move(1,103,101,1000,500);turn.up(1);assert.equal(turn.update(.05).held,false);
  turn.down(1,100,100);for(let x=100;x<=300;x+=10)turn.move(1,x,100+(x-100)/2,1000,500);
  let now=turn.update(.05);assert.ok(now.yaw>50&&now.pitch>HOME+10&&now.held);
  run(()=>turn.update(.05),20);assert.equal(turn.update(.05).yaw,now.yaw); // as long as the finger is down
  turn.up(1);run(()=>turn.update(.05),STAY-.5);assert.equal(turn.update(.05).yaw,now.yaw);
  now=run(()=>turn.update(.05),5);assert.deepEqual(now,{yaw:0,pitch:HOME,zoom:1,held:false});
  turn.down(1,0,0);turn.down(2,100,0);turn.move(2,110,0,1000,500);turn.move(2,220,0,1000,500);assert.ok(turn.update(.05).zoom>1.5);
  turn.home();assert.equal(turn.update(.05).held,false);
  for(const bad of [NaN,Infinity])turn.move(1,bad,bad,1000,500);assert.equal(turn.update(.05).yaw,0);
});

test('stripes appear while the car brakes, closer the harder it does',()=>{
  const update=createBrakeStripes(),go=d=>run(()=>update(d,.05),3);
  assert.equal(go(.2),null);const mild=go(1),hard=go(3.5);assert.ok(mild.level===1&&hard.spacing<mild.spacing-1);assert.equal(go(0),null);
  assert.equal(brakeDemand(car(10),{longActive:true},{accels:[-1.4]}),1.4);assert.equal(brakeDemand(car(0),{longActive:true},{accels:[-1.4]}),0);
  assert.equal(brakeDemand(car(10,'drive',{aEgo:-2}),null,null),0);assert.equal(brakeDemand(car(10,'drive',{aEgo:-2,brakeLights:true}),null,null),2);
  assert.equal(brakeDemand(null),0);assert.equal(brakeDemand(car(10),{longActive:true},{accels:[NaN]}),0);
  assert.deepEqual(stripeTips({spacing:2,phase:.5},3,9),[4,6,8]);
});

test('marks stay finite, end with the path and need no more than they have',()=>{
  const actor={x:20,y:3,turn:0,half:2.3,width:.95,line:6,way:Math.PI,mark:1,opacity:1};
  const quads=markQuads({stripes:{level:1,spacing:2,phase:.2},front:3,at:x=>x>30?NaN:0,end:60,actors:[actor]});
  assert.ok(quads.length>20&&quads.every(([corners,color,opacity])=>corners.flat().every(Number.isFinite)&&color.length===3&&opacity>0&&opacity<=1));
  assert.ok(Math.min(...markQuads({actors:[actor]}).flatMap(([c])=>c.map(p=>p[0])))<14); // towards us
  const marks=createMotionMarks(T);assert.equal(marks.update({}),0);assert.equal(marks.mesh.visible,false);
  assert.ok(marks.update({actors:Array(200).fill(actor)})<=1600&&marks.mesh.visible);marks.dispose();
});

test('a dimmed vehicle gets its own paint back and does not change the others',()=>{
  const paint=new T.MeshBasicMaterial({color:'#ffffff'}),a=new T.Mesh(new T.PlaneGeometry(),paint),b=new T.Mesh(a.geometry,paint),dimmer=createDimmer();
  dimmer.apply(a,1,true);assert.ok(a.material!==paint&&a.material.color.r<.7&&b.material===paint&&paint.color.r===1);
  dimmer.restore(a);assert.equal(a.material,paint);dimmer.apply(a,0,true);assert.equal(a.material,paint);dimmer.dispose();
});

test('parked, moving and crossing vehicles are told apart, one that waits like us is not parked',()=>{
  const judged=(rows,speed,seconds,cause=null)=>{const steady=createSteadyTracks();let out;
    for(let t=0;t<seconds*1000;t+=50)out=steady(rows(t/1000).map(([kind,x,y],i)=>({id:'device:'+i,kind,x,y})),1000+t,{speed,turn:0,path:()=>0,cause});
    return Object.fromEntries(out.map(o=>[o.kind,o]));};
  let o=judged(t=>[['van',50-10*t,4.6],['car',20,-3.4]],10,3);
  assert.ok(o.van.still===1&&o.car.still===0&&o.car.line>2);
  o=judged(t=>[['truck',18,11-4*t],['van',9,3.4]],0,1.8);assert.ok(o.truck.mark===1&&o.van.mark===0&&o.van.still===0);
  o=judged(()=>[['car',25,0]],10,2,[25.5,.1]);assert.equal(o.car.mark,1);
});
