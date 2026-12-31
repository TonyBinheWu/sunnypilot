import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createParkedTransition,stoppedInPark,bindParkedPanel} from '../src/features/cockpit/parked_view.js';
import {telemetry} from '../src/features/cockpit/state.js';
import {sceneCamera,sceneProjection} from '../src/features/cockpit/scene_camera.js';
import {VEHICLE_SKINS} from '../src/features/cockpit/vehicle.js';
import {showroomModels} from '../src/features/cockpit/showroom.js';

const park={canValid:true,gearShifter:'park',vEgo:0};
test('only fresh stopped P confirms on two samples and motion, reverse, neutral or stale data cancel the animation',()=>{
  const s=createParkedTransition();
  for(const patch of [{canValid:false},{canTimeout:true},{_sourceInvalid:true},{gearShifter:'reverse'},
    {gearShifter:'neutral'},{vEgo:.1},{vEgo:-.1},{vEgo:NaN},{vEgo:null}]){
    assert.equal(s.update(park,0,0),null);
    assert.equal(s.update(park,100,100).orbit,0);
    assert.ok(s.update(park,200,250).orbit>0);
    assert.equal(s.update({...park,...patch},300,300),null);
  }
  for(const [stamp,now] of [[null,0],[0,501],[100,99],[NaN,100]])assert.equal(stoppedInPark(park,stamp,now),false);
  assert.equal(s.update(park,200,200),null);
  assert.equal(s.update(park,200,650),null);
  assert.equal(s.update(park,850,850),null);
  assert.equal(s.update(park,880,880).orbit,0);
  assert.equal(s.update(park,880,1381),null);
  assert.equal(s.update(park,1450,1450),null);
  assert.equal(s.update(park,1550,1550,true).done,true);
  assert.equal(s.update(park,1600,1600).done,true);
  s.reset();
  assert.equal(s.update(park,1700,1700),null);
});

test('the speed filter swinging around zero after a stop does not start the way around the car again',()=>{
  // The gains of update_speed_kf, 100 times a second, after braking from 1 m/s to a stop
  let v=1,a=-1,wheel=1,below=0,last=-1;
  const filter=()=>{const e=wheel-v;[v,a]=[v+.01*a+.17406038913518396*(e-.01*a),a+1.6592563982783999*(e-.01*a)];};
  for(let i=0;i<100;i++){wheel=Math.max(0,wheel-.01);filter();}
  while(Math.abs(v)>=.1)filter();
  const s=createParkedTransition();
  s.update({...park,vEgo:v},0,0);
  for(let t=10;t<=3000;t+=10){
    filter();if(v<0)below++;
    const step=s.update({...park,vEgo:v},t,t);
    assert.ok(step&&step.orbit>=last,'stopped at '+t);last=step.orbit;
    assert.equal(telemetry(new Map([['carState',{...park,vEgo:v}],['selfdriveState',{enabled:false}],['carControl',{latActive:false,longActive:false}]])).parked,true);
  }
  assert.ok(below>50);
  assert.equal(last,1);
});

test('continuous 135 degree orbit from the actual driving pose with rear framing, traffic fades before controls',()=>{
  const s=createParkedTransition();
  const view={distance:7.2,roadOverview:true,skinScale:VEHICLE_SKINS.sorento.scale,rearPoints:[{rearRadar:true,x:-14,y:1}]};
  const start=sceneCamera(778,598,view);
  s.update(park,0,0);
  let last=start;
  for(let t=0;t<=2000;t+=20){
    const step=s.update(park,80+t,80+t);
    const spec=sceneCamera(778,598,{...view,parkStart:start,parkOrbit:step.orbit});
    if(!t)assert.deepEqual(spec.position,start.position);
    if(step.controls>0)assert.equal(step.fade,1);
    if(t>1400)assert.deepEqual(step,{orbit:1,fade:1,controls:1,done:true});
    assert.ok(spec.range<=last.range+1e-6);
    const angle=pose=>Math.atan2(pose.position[1],-pose.position[0]);
    assert.ok(Math.abs(angle(spec)-angle(last))<.06);
    assert.ok(Math.abs(1/spec.range-1/last.range)<.003);
    last=spec;
  }
  assert.ok(last.position[0]>0 && Math.abs(last.position[0]-last.position[1])<1e-6);
  assert.deepEqual(last.pivot,start.pivot);
});

test('the actual parked meshes fit between the touch columns in 3-pane, split and portrait layouts',()=>{
  for(const id of Object.keys(showroomModels)){
    const buf=readFileSync(new URL('../assets/showroom/'+id+'.bin',import.meta.url));
    for(const [w,h] of [[778,598],[661,598],[525,380],[390,580]]){
      const project=sceneProjection(w,h,{roadOverview:true,parkOrbit:1,distance:7.2,skinScale:VEHICLE_SKINS[id].scale});
      let left=w,right=0,top=h,bottom=0;
      for(let p=0;p<buf.length;p+=10){
        const [x,y]=project(buf.readInt16LE(p)*.0001,-buf.readInt16LE(p+2)*.0001,buf.readInt16LE(p+4)*.0001);
        left=Math.min(x,left);right=Math.max(x,right);top=Math.min(y,top);bottom=Math.max(y,bottom);
      }
      assert.ok(left>w*.21 && right<w*.79 && top>h*.18 && bottom<h*.76,id+' '+w);
    }
  }
});

test('unconnected body controls explain the limitation and clear local UI on departure',()=>{
  const key={addEventListener(name,fn){this[name]=fn;},getAttribute:()=>'車門解鎖',removeAttribute(name){delete this[name];}};
  const nodes={kiaParked:{style:{},querySelectorAll:()=>[key]},parkFeedback:{},parkModel:{}};
  const panel=bindParkedPanel({getElementById:id=>nodes[id]},{dataset:{},style:{setProperty(){}}});
  panel({done:false,controls:.5,fade:1},VEHICLE_SKINS.ev6);
  assert.equal(key.disabled,true);
  panel({done:true,controls:1,fade:1},VEHICLE_SKINS.ev6);
  key.click();
  assert.match(nodes.parkFeedback.textContent,/未連接車輛控制/);
  assert.equal(key['aria-pressed'],undefined);
  panel(null,null);
  assert.equal(key.disabled,true);
  assert.equal(nodes.parkFeedback.textContent,'');
  assert.ok(nodes.kiaParked.hidden);
});

import {createParkInteraction} from '../src/features/cockpit/park_interaction.js';
import {createClusterBody} from '../src/features/cockpit/cluster_body.js';

const drive={...park,gearShifter:'drive',vEgo:2};
test('D retraces a complete or interrupted P orbit, with immediate cancellation on failure or reduced motion',()=>{
  for(const length of [400,1380]){
    const s=createParkedTransition(),frames=[];
    s.update(park,0,0);
    for(let i=0;i<=length;i+=20)frames.push(s.update(park,100+i,100+i));
    for(let i=0;i<length;i+=20){
      const t=100+length+i,back=s.update(drive,t,t),frame=frames.pop();
      assert.equal(back.returning,true);
      assert.equal(back.done,false);
      for(const key of ['orbit','fade','controls'])assert.equal(back[key],frame[key]);
    }
    const end=100+length*2;
    assert.equal(s.update(drive,end,end),null);
  }
  const s=createParkedTransition();
  s.update(park,0,0);s.update(park,100,100);
  const back=s.update(drive,390,390);
  const forward=s.update(park,390,390);
  assert.equal(forward.orbit,back.orbit);
  assert.equal(s.update(drive,420,420,true),null);
  s.update(park,500,500);s.update(park,550,550,true);
  assert.equal(s.update(drive,600,600).returning,true);
  assert.equal(s.update(drive,600,1101),null);
});

function interaction(storage=null){
  let time=0;
  const handlers={},pointers=new Set(),reset={};
  const root={dataset:{},querySelector:()=>reset,getBoundingClientRect:()=>({width:600}),
    addEventListener(name,fn,options){
      handlers[name]=fn;
      options.signal.addEventListener('abort',()=>delete handlers[name]);
    },
    hasPointerCapture:id=>pointers.has(id),setPointerCapture:id=>pointers.add(id),releasePointerCapture:id=>pointers.delete(id)};
  if(storage)root.ownerDocument={defaultView:{localStorage:storage},getElementById:()=>null};
  const controller=createParkInteraction(root,()=>time,()=>{});
  const send=(type,id,x,y=0)=>handlers['pointer'+type]({target:{closest:()=>false},button:0,
    pointerId:id,clientX:x,clientY:y,preventDefault(){}});
  return {controller,reset,handlers,send,root,frame(t,step={done:true},instant=false){
    time=t;return controller.sample(step,'sorento',true,instant,t);
  }};
}
test('one-finger orbit wraps 360°, pinch does not rotate, cancellation never leaves a stuck gesture',()=>{
  const {send,frame,root,reset,handlers,controller}=interaction();
  frame(0);
  send('down',1,0);
  send('move',1,150);
  assert.equal(frame(10).yaw,-135);
  send('move',1,600);
  assert.equal(frame(20).yaw,135);
  send('down',2,510);send('move',2,420);
  assert.equal(frame(30).zoom,1.8);
  assert.equal(reset.textContent,'180%');
  send('move',2,590);
  assert.equal(frame(40).zoom,.65);
  assert.equal(frame(40).yaw,135);
  send('cancel',2,590);send('move',1,610);
  assert.equal(frame(50).yaw,141);
  send('up',1,610);
  assert.equal(root.dataset.orbiting,undefined);
  handlers.click({target:{closest:()=>({dataset:{lens:'reset'}})}});
  assert.equal(frame(710).zoom,1);
  assert.equal(frame(710).yaw,135);
  controller.destroy();
  assert.equal(Object.keys(handlers).length,0);
});

test('preview can reverse in mid-open, several panels move independently, D closes all and releases zoom',()=>{
  const {controller,frame,send}=interaction();
  frame(0);
  assert.ok(controller.toggle('door'));
  const halfway=frame(340);
  assert.equal(halfway.parts.door,.5);
  assert.equal(controller.toggle('door'),false);
  assert.equal(frame(340).parts.door,.5);
  assert.equal(frame(680).parts.door,0);
  for(const part of ['door','frunk','trunk','charge'])controller.toggle(part);
  const open=frame(2000);
  assert.deepEqual(open.parts,{door:1,frunk:1,trunk:1,charge:1});
  send('down',1,15);send('move',1,60);
  const pose=frame(2050);
  const exit={returning:true,done:false};
  assert.deepEqual(frame(2050,exit).parts,open.parts);
  send('move',1,120);
  assert.equal(frame(2220,exit).yaw,pose.yaw);
  assert.equal(frame(2220,exit).parts.trunk,.5);
  assert.equal(frame(2400,exit).parts.charge,0);
  assert.equal(frame(2600,null),null);
  assert.equal(frame(3000).yaw,135);
  assert.deepEqual(frame(3000).parts,{});
  controller.destroy();
});

test('all preloaded bodies have articulated panels, fixed hinges and exact closed geometry',()=>{
  for(const id of Object.keys(showroomModels)){
    const b=readFileSync(new URL('../assets/showroom/'+id+'.bin',import.meta.url));
    const asset={id,height:1.7,data:b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength)},body=createClusterBody();
    const draw=parts=>body.update(asset,{id},{},null,parts);
    const closed=draw().geometry;
    const mesh=draw({door:1,frunk:1,trunk:1,charge:1});
    const {joint,position}=mesh.geometry.attributes;
    const joints=new Set(joint.array);
    for(const n of [0,1,2,5,6,7])assert.ok(joints.has(n),id+' panel '+n);
    if(!['qt500','k2500','porter2'].includes(id))assert.ok(joints.has(3)&&joints.has(4));
    assert.ok(position.array.every(Number.isFinite));
    for(let i=0;i<joint.count;i+=3){
      assert.equal(joint.getX(i),joint.getX(i+1));
      assert.equal(joint.getX(i),joint.getX(i+2));
    }
    const matrices=mesh.material.uniforms.joints.value;
    for(const index of joints)assert.ok(Math.abs(matrices[index].determinant()-1)<1e-6);
    assert.ok(matrices[0].equals(matrices[0].clone().identity()));
    assert.equal(draw({door:0,frunk:0,trunk:0,charge:0}).geometry,closed);
    body.dispose();
  }
});

test('Sorento driver preview moves just the left front hinge and closes on departure',()=>{
  const {controller,frame}=interaction();
  frame(0);
  assert.ok(controller.toggle('driver'));
  assert.equal(frame(380).parts.driver,.5);
  const opened=frame(900);
  assert.equal(opened.yaw,0);
  const b=readFileSync(new URL('../assets/showroom/sorento.bin',import.meta.url));
  const asset={id:'sorento',height:1.7,data:b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength)};
  const body=createClusterBody();
  const update=parts=>body.update(asset,{id:asset.id},{},null,parts).material.uniforms.joints.value;
  const joints=update(opened.parts);
  assert.ok(!joints[1].equals(joints[0]));
  for(const joint of joints.slice(2))assert.ok(joint.equals(joints[0]));
  update({door:1});
  assert.ok(joints[1].equals(joints[0]));
  for(const joint of joints.slice(2,5))assert.ok(!joint.equals(joints[0]));
  const exit={returning:true,done:false};
  frame(1000,exit);
  assert.equal(frame(1400,exit).parts.driver,0);
  controller.sample({done:true},'ev6',true,false,1500);
  assert.equal(controller.toggle('driver'),false);
  body.dispose();
  controller.destroy();
});

test('Kia road pinch and zoom buttons are independent of the parked orbit',()=>{
  const {controller,frame,handlers,send}=interaction();
  frame(0,null);
  send('down',1,100);send('move',1,110);
  assert.equal(controller.driveZoom,1);
  send('down',2,210);send('move',2,250);
  assert.equal(controller.driveZoom,1.4);
  send('move',2,410);
  assert.equal(controller.driveZoom,1.8);
  send('up',1,110);send('up',2,410);
  const click=driveLens=>handlers.click({target:{closest:()=>({dataset:{driveLens}})}});
  click('reset');click('out');
  assert.equal(controller.driveZoom,.9);
  assert.equal(frame(10).zoom,1);
  handlers.wheel({deltaY:-100,preventDefault(){}});
  assert.ok(frame(20).zoom>1);
  frame(30,null);
  assert.equal(controller.driveZoom,.9);
  controller.resetDrive();
  assert.equal(controller.driveZoom,1);
  controller.destroy();
});

test('independent parked and driving zoom locks survive a restart without restoring an open door',()=>{
  const store=new Map();
  const storage={getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v),removeItem:k=>store.delete(k)};
  const click=(app,dataset)=>app.handlers.click({target:{closest:()=>({dataset})}});
  let app=interaction(storage);
  app.frame(0);
  for(let i=0;i<9;i++)click(app,{lens:'in'});
  click(app,{zoomLock:'park'});
  assert.equal(app.controller.toggle('trunk'),true);
  click(app,{lens:'reset'});
  app.handlers.wheel({deltaY:200,preventDefault(){}});
  app.send('down',1,100);app.send('down',2,200);app.send('move',2,150);
  assert.equal(app.frame(1).zoom,1.8);
  app.send('up',2,150);app.send('move',1,120);
  assert.notEqual(app.frame(2).yaw,135);
  app.controller.clear();
  assert.deepEqual(app.frame(3).parts,{});
  assert.equal(app.frame(4).zoom,1.8);
  app.frame(5,null);
  click(app,{driveLens:'in'});click(app,{zoomLock:'drive'});
  app.controller.resetDrive();
  assert.equal(app.controller.driveZoom,1.1);
  app.controller.destroy();

  app=interaction(storage);
  assert.equal(app.controller.driveZoom,1.1);
  assert.equal(app.frame(0).zoom,1.8);
  click(app,{zoomLock:'park'});click(app,{lens:'out'});
  assert.equal(app.frame(1).zoom,1.7);
  app.controller.destroy();
  app=interaction(storage);
  assert.equal(app.frame(2).zoom,1);
  assert.equal(app.controller.driveZoom,1.1);
  app.controller.destroy();
});

test('invalid or inaccessible zoom preferences leave the controls usable',()=>{
  for(const getItem of [()=> 'NaN',()=> '4',()=>{throw Error('blocked');}]){
    const app=interaction({getItem});
    assert.equal(app.frame(0).zoom,1);
    app.handlers.click({target:{closest:()=>({dataset:{zoomLock:'park'}})}});
    app.handlers.click({target:{closest:()=>({dataset:{lens:'in'}})}});
    assert.equal(app.frame(1).zoom,1.1);
    app.controller.destroy();
  }
});
