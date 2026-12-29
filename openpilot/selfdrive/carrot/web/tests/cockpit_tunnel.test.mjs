import test from 'node:test';
import assert from 'node:assert/strict';
import {belowCeiling,createTunnel,createTunnelMotion} from '../src/features/cockpit/tunnel.js';
import {createSceneVisit} from '../src/features/cab/scene_visit.js';
import {createDayNight} from '../src/features/cab/steady_link.js';
import {sceneCamera} from '../src/features/cockpit/scene_camera.js';

const light=(start,end,tunnel=false,outside=false)=>({span:[start,end],tunnel,outside});

test('the tunnel comes nearer between two answers, stands still with the car and goes away',()=>{
  const motion=createTunnelMotion();
  assert.equal(motion(null,20,0),null);
  assert.equal(motion({tunnel:false,span:null},20,50),null);
  assert.equal(motion(light(100,400),20,100).start,100);
  let now=100;const run=(seconds,feed,speed=20)=>{let t;for(let i=0;i<seconds*20;i++){now+=50;t=motion(feed,speed,now);}return t;};
  assert.ok(Math.abs(run(2,null).start-60)<.1,'late answers do not stop it');
  const waiting=motion(null,0,now),after=run(3,null,0);
  assert.equal(after.start,waiting.start);assert.equal(after.travel,waiting.travel);
  assert.equal(after.low,0);
  const inside=run(3,light(-30,200,true),20);
  assert.equal(inside.low,1);assert.ok(inside.start<-28&&inside.end<201);
  const past=run(.2,{tunnel:false,span:null});
  assert.equal(past.shown,false);assert.ok(past.low<1&&past.low>0,'the view rises again');
  assert.equal(run(2,{tunnel:false,span:null}),null);
});

test('inside, the view is below the ceiling and behind the car, on wide and tall screens',()=>{
  for(const [w,h] of [[1280,640],[600,1024]]){
    const spec=sceneCamera(w,h,{roadOverview:true,pitch:34,distance:10.5});
    assert.equal(belowCeiling(spec,0),spec);
    const low=belowCeiling(spec,1,h>w);
    assert.ok(low.position[2]<5.2&&low.position[2]>2&&low.position[0]<-6);
    assert.ok(belowCeiling(spec,.5,h>w).position[2]<spec.position[2]);
  }
});

test('walls follow the road, are bounded, and nothing is drawn without a tunnel',()=>{
  const tunnel=createTunnel(),path={x:[0,60,120],y:[0,3,12]};
  assert.equal(tunnel.update(null,path),false);assert.equal(tunnel.group.visible,false);
  for(const [start,end] of [[90,400],[-400,30],[-20,400],[-60,-5],[-400,-20]]){
    const drawn=tunnel.update({shown:true,dark:false,start,end,travel:5,low:0},path,{night:true});
    assert.equal(drawn,end>-16,start+' '+end);
    if(!drawn)continue;
    const {near,far,bend,alpha}=tunnel.group.children[0].material.uniforms;
    assert.ok(near.value>=-16&&far.value<=120&&far.value>near.value&&alpha.value>=0&&alpha.value<=1);
    assert.ok([...bend.value].every(Number.isFinite)&&Math.abs(bend.value.at(-1)-12)<.01);
  }
  assert.equal(tunnel.update({shown:true,start:-5,end:NaN,travel:0,low:1},path),false);
  tunnel.dispose();
});

test('the 3D view opens for P and a tunnel, and the page from before comes back',()=>{
  const visit=createSceneVisit(),ask=(panel,car,more={})=>visit({panel,car,tunnel:false,...more});
  assert.equal(ask('map','park'),null,'a page opened in P stays');
  assert.equal(ask('map','drive'),null);
  assert.equal(ask('map',null),null);
  assert.equal(ask('map','park'),'scene');
  assert.equal(ask('scene','park'),null);
  assert.equal(ask('scene',null),null,'a gap changes nothing');
  assert.equal(ask('scene','drive',{swinging:true}),null);
  assert.equal(ask('scene','drive'),'map');
  assert.equal(ask('camera','park'),'scene');
  assert.equal(ask('scene','drive'),'camera');
  // Another page chosen meanwhile stays
  assert.equal(ask('map','park'),'scene');assert.equal(ask('music','park'),null);assert.equal(ask('music','drive'),null);
  assert.equal(ask('music','park'),null);assert.equal(ask('scene','drive'),null,'opened by the driver');
  // Tunnel
  assert.equal(ask('map','drive',{tunnel:true}),'scene');
  assert.equal(ask('scene','drive',{tunnel:true}),null);
  assert.equal(ask('scene','drive'),'map');
  assert.equal(ask('map','drive',{tunnel:true}),'scene');
  assert.equal(ask('map','drive',{tunnel:true}),null,'the driver went back to the map in the tunnel');
  assert.equal(ask('camera','drive'),null);
  assert.equal(ask('camera','drive',{tunnel:true}),null,'the live picture shows the real one');
});

test('daylight behind a tunnel counts at once, a gap in between does not',()=>{
  const shade=createDayNight(),day={night:false,ambient:false},dark={night:true,ambient:true,tunnel:true};
  const at=(now,light)=>shade(now,{choice:'device',light,hour:12}).night;
  assert.equal(at(0,day),false);assert.equal(at(100,dark),true);assert.equal(at(5000,dark),true);
  assert.equal(at(5200,{night:false,ambient:false,tunnel:true}),false);
  assert.equal(at(9000,{night:true,ambient:true}),false);assert.equal(at(12100,{night:true,ambient:true}),true);
});
