import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createClusterBody} from '../src/features/cockpit/cluster_body.js';
import {vehicleLamps} from '../src/features/cockpit/vehicle_lamps.js';
import {pageSlice,scrollPage} from '../src/features/cockpit/wide_pages.js';

function surface(id){
  const bytes=readFileSync(new URL('../assets/showroom/'+id+'.bin',import.meta.url));
  return {id,height:1.7,data:bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength)};
}

test('Sorento physical envelope, split stop lamps and direction indicators are preserved in the road scene',()=>{
  const body=createClusterBody(),source=surface('sorento');
  const mesh=body.update(source,{id:'sorento',paint:'#aabbcc',finish:'roof'},{left:true,brake:true});
  const {position,slot}=mesh.geometry.attributes;
  const data=new DataView(source.data);
  assert.ok(position.count>30000);
  const lights=new Set(),guides=new Set();
  const originalCount=data.byteLength/10;
  for(let i=originalCount;i<position.count;i++){
    assert.equal(slot.getX(i),8);
    assert.equal(mesh.geometry.attributes.joint.getX(i),0);
    assert.ok(position.getX(i)>1.7&&position.getZ(i)>.94);
    guides.add(Math.sign(position.getY(i)));
  }
  assert.equal(guides.size,2);
  for(let i=0;i<originalCount;i++){
    assert.ok(Math.abs(position.getY(i)+data.getInt16(i*10+2,true)/10000)<1e-6);
    if(position.getX(i)<-2 && Math.abs(position.getY(i))>.5 && position.getZ(i)>.7)
      lights.add(slot.getX(i)*Math.sign(position.getY(i)));
  }
  assert.ok([4,-4,5,-5].every(n=>lights.has(n)));
  mesh.geometry.computeBoundingBox();
  const {max,min}=mesh.geometry.boundingBox;
  assert.ok(Math.abs(max.x-min.x-4.815)<.06);
  assert.ok(Math.abs(max.z-1.70)<1e-5);
  const uniforms=mesh.material.uniforms;
  assert.equal(uniforms.finish.value,2);
  assert.deepEqual(uniforms.lamps.value.toArray(),[1,0,1,0]);
  assert.equal(body.update(source,{id:'sorento',finish:'matte'},{right:true}),mesh);
  assert.equal(uniforms.finish.value,1);
  assert.deepEqual(uniforms.lamps.value.toArray(),[0,0,0,1]);
  let released=0;
  mesh.geometry.addEventListener('dispose',()=>released++);
  assert.equal(body.update(source,{id:'ev6'},{}),null);
  assert.equal(released,1);
  assert.notEqual(body.update(surface('ev6'),{id:'ev6'},{}),mesh);
  body.dispose();
});

test('stale telemetry and predictions cannot illuminate the cluster',()=>{
  const raw={leftBlinker:true,rightBlinker:true,brakeLights:true};
  const dark={brake:false,left:false,right:false};
  assert.deepEqual(vehicleLamps(raw,false,1000),{brake:true,left:true,right:true});
  assert.deepEqual(vehicleLamps(raw,false,1550),{...dark,brake:true});
  assert.deepEqual(vehicleLamps(raw,true,1000),dark);
  assert.deepEqual(vehicleLamps({brakePressed:true,indicatorPrepare:true,aEgo:-3},false,1000),dark);
});

test('settings cover every item exactly once, clamping after group changes',()=>{
  for(const size of [2,4]){
    const seen=[];
    const {pages}=pageSlice(23,size,0);
    for(let p=0;p<pages;p++){
      const {start,end}=pageSlice(23,size,p);
      for(let i=start;i<end;i++)seen.push(i);
    }
    assert.deepEqual(seen,Array.from({length:23},(_,i)=>i));
    assert.deepEqual(pageSlice(0,size,4),{page:0,pages:1,start:0,end:0});
    assert.deepEqual(pageSlice(1,size,4),{page:0,pages:1,start:0,end:1});
  }
});

test('two-row dashcam paging snaps to rows and handles a partially filled last page',()=>{
  const height=570,total=9*290-10;
  for(const [offset,expected] of [[0,0],[580,1],[1160,2],[1740,3],[total-height,4]]){
    const p=scrollPage(height,total,offset,true);
    assert.deepEqual(p,{page:expected,pages:5,step:580,limit:total-height});
  }
  assert.equal(scrollPage(570,570,0,true).pages,1);
  assert.equal(scrollPage(0,0,0,true).pages,1);
});

import {unpackTemplates,templateGeometry} from '../src/features/cockpit/scene_assets.js';
import {ANIMALS,IMAGE_ONLY_CLASSES} from '../src/features/drive/contents/vision/hud/object_classes.js';
import {VEHICLE_SKINS} from '../src/features/cockpit/vehicle.js';
import {showroomModels} from '../src/features/cockpit/showroom.js';

test('packaged static templates cover other silhouettes, animals and observation-only classes',()=>{
  const bytes=readFileSync(new URL('../assets/scene-extras-v1.bin',import.meta.url));
  const data=bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength);
  const models=unpackTemplates(data);
  for(const kind of [...ANIMALS,...IMAGE_ONLY_CLASSES,'crosswalk']){
    const mesh=templateGeometry(models.get(kind));
    assert.ok(mesh.attributes.position.count>0);
    assert.ok(mesh.attributes.normal.array.every(Number.isFinite));
    mesh.dispose();
  }
  for(const id of Object.keys(VEHICLE_SKINS)){
    if(id==='generic'||showroomModels[id])continue;
    const record=models.get('ego/'+id);
    for(const side of ['left','right','brake']){
      const mesh=templateGeometry(record,{id},{[side]:true});
      assert.ok(mesh.attributes.formosaLamp.array.some(v=>v>0),id+' '+side);
      mesh.dispose();
    }
  }
  assert.throws(()=>unpackTemplates(data.slice(0,-1)));
  assert.throws(()=>unpackTemplates(new ArrayBuffer(24)));
});

test('Sorento front sweep and validated beam levels are independent and clear on stale car state',()=>{
  const body=createClusterBody(),id='sorento',source=surface(id);
  function render(data,at,stale=false){
    const lamps=vehicleLamps(data,stale,at,id);
    const u=body.update(source,{id},lamps).material.uniforms;
    return [u.lamps.value.y,...u.frontLight.value.toArray()];
  }
  const left={leftBlinker:true,lightingStateValid:true,lowBeamOn:true};
  assert.deepEqual(render(left,360),[1,1,-1,0]);
  assert.deepEqual(render(left,500),[1,0,-1,0]);
  assert.deepEqual(render({rightBlinker:true,lightingStateValid:true,highBeamOn:true},360),[1,-1,1,1]);
  assert.deepEqual(render({...left,lightingStateValid:false,highBeamOn:true},360),[0,1,-1,0]);
  assert.deepEqual(render(left,360,true),[0,-1,-1,0]);
  body.dispose();
});

test('only the MQ4 facelift uses the split rear lens and a separate position light uniform',()=>{
  const body=createClusterBody();
  const signals={tailLights:true,brakeLights:true,leftBlinker:true,rightBlinker:true};
  for(const id of ['sorento','sorento2022','ev9']){
    const source=surface(id);
    const update=(ms,stale=false)=>body.update(source,{id},vehicleLamps(signals,stale,ms)).material.uniforms;
    const u=update(120);
    assert.equal(u.facelift.value,id==='sorento');
    assert.equal(u.tailOn.value,true);
    assert.deepEqual(u.lamps.value.toArray(),[1,0,1,1]);
    assert.deepEqual(update(610).lamps.value.toArray(),[1,0,0,0]);
    assert.equal(u.tailOn.value,true);
    assert.deepEqual(update(1120,true).lamps.value.toArray(),[0,0,0,0]);
    assert.equal(u.tailOn.value,false);
    const dayBrake=body.update(source,{id},vehicleLamps({brakeLights:true,tailLights:false})).material.uniforms;
    assert.deepEqual(dayBrake.lamps.value.toArray(),[1,0,0,0]);
    assert.equal(dayBrake.tailOn.value,false);
    const tailOnly=body.update(source,{id},{tail:true}).material.uniforms;
    assert.deepEqual(tailOnly.lamps.value.toArray(),[.32,0,0,0]);
    assert.equal(tailOnly.tailOn.value,true);
  }
  body.dispose();
});
