import {createHash} from 'node:crypto';
import joints from '../src/features/cockpit/sorento_parts.json' with {type:'json'};
import {createClusterBody} from '../src/features/cockpit/cluster_body.js';
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {paintOptions,liveries,finishValue,showroomModels,validMesh} from '../src/features/cockpit/showroom.js';
import {resolveVehicleSkin} from '../src/features/cockpit/vehicle.js';

test('each Taiwan showcase ID resolves to a bounded local triangle mesh with paintable surfaces',()=>{
  const names=['ev6','ev9','sorento','sorento2022','carnival','sportage','picanto','stonic','k2500','staria','stariavan','stariacamper','palisade','kona','inster','venue','santafe','mufasa','tucson','tucsonpremium','custin','porter2','ioniq5n','qt500','ioniq5'];
  assert.deepEqual(Object.keys(showroomModels).sort(),names.sort());
  for(const id of names){
    assert.equal(resolveVehicleSkin({CarName:'KIA '+id}).id,id);
    const data=readFileSync(new URL('../assets/showroom/'+id+'.bin',import.meta.url));
    assert.ok(validMesh(data.buffer.slice(data.byteOffset,data.byteOffset+data.length),id));
    assert.ok(data.length/30>7500,id);
    const slots=new Set(),brakes=new Set(),signals=new Set();
    for(let offset=0;offset<data.length;offset+=10){
      const slot=data[offset+9];
      assert.ok(slot<8);
      slots.add(slot);
      if(slot===5 && data.readInt16LE(offset)<0 && Math.abs(data.readInt16LE(offset+2))>5000)
        signals.add(Math.sign(data.readInt16LE(offset+2)));
      if(slot===4 && data.readInt16LE(offset)<0 && Math.abs(data.readInt16LE(offset+2))>5000)
        brakes.add(Math.sign(data.readInt16LE(offset+2)));
      assert.ok(Math.abs(data.readInt16LE(offset))<27000);
    }
    assert.equal(signals.size,2,id+' separate rear indicators');
    assert.equal(brakes.size,2,id+' rear lamps on both sides');
    assert.ok([0,1,2,4].every(slot=>slots.has(slot)),id);
  }
});
test('showroom accepts only bounded triangle buffers and local finish choices',()=>{
  for(const invalid of [null,new ArrayBuffer(0),new ArrayBuffer(31),new ArrayBuffer(600030)])assert.equal(validMesh(invalid),false);
  for(const name of ['gloss','matte','roof','stripe'])assert.equal(finishValue(name),name);
  assert.equal(finishValue('url(https://bad)'),'gloss');
});

test('Sorento has a solid painted roof and a separate centre stop lens above the rear glass',()=>{
  const bytes=readFileSync(new URL('../assets/showroom/sorento.bin',import.meta.url));
  let roof=0,stop=0;
  for(let i=0;i<bytes.length;i+=10){
    const x=bytes.readInt16LE(i),y=bytes.readInt16LE(i+2),z=bytes.readInt16LE(i+4),material=bytes[i+9];
    if(x< -19000 && z>15000 && Math.abs(y)<3800 && material===4)stop++;
    if(x> -17000 && x<0 && Math.abs(y)<5000 && z>16300){
      assert.notEqual(material,2);
      if(material===0)roof++;
    }
  }
  assert.ok(roof>0&&stop>0);
});

test('Sorento imports match their packed articulation ranges and close without stale transforms',()=>{
  const hashes=new Set();
  for(const [id,info] of Object.entries(joints)){
    const bytes=readFileSync(new URL('../assets/showroom/'+id+'.bin',import.meta.url));
    const data=bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength);
    assert.equal(createHash('sha256').update(bytes).digest('hex'),info.sha256);
    hashes.add(info.sha256);
    assert.equal(info.triangles.length,8);
    assert.ok(info.triangles.every(n=>n>0));
    assert.equal(validMesh(data,id),true);
    assert.equal(validMesh(data.slice(30),id),false);
    assert.equal(validMesh(data,'ev6'),false);
    const source={id,height:1.7,data},body=createClusterBody();
    const show=parts=>body.update(source,{id,finish:'gloss'},{},null,parts);
    const mesh=show({driver:1}),{joint,position,slot}=mesh.geometry.attributes;
    let start=0;
    for(const [bone,count] of info.triangles.entries()){
      const end=start+3*count;
      assert.ok(joint.array.subarray(start,end).every(n=>n===bone));
      if(bone>=1&&bone<=4){
        const mats=new Set(slot.array.subarray(start,end));
        assert.ok(mats.has(0)&&mats.has(2),'paint and glazing swing together');
        for(let i=start;i<end;i++)assert.ok(position.getY(i)*(bone%2?-1:1)>0);
      }
      start=end;
    }
    assert.equal(start*10,data.byteLength);
    // Only the facelift adds two fixed front guides (10 quads per side).
    assert.equal(position.count,start+(id==='sorento'?2*10*6:0));
    assert.ok(joint.array.subarray(start).every(n=>n===0));
    assert.ok(slot.array.subarray(start).every(n=>n===8));
    const transforms=mesh.material.uniforms.joints.value;
    for(const [parts,moving] of [[{driver:1},[1]],[{door:1},[2,3,4]],[{trunk:1},[6]],[{frunk:1},[5]],[{charge:1},[7]],[null,[]]]){
      assert.equal(show(parts),mesh);
      for(let j=1;j<8;j++)assert.equal(!transforms[j].equals(transforms[0]),moving.includes(j));
    }
    body.dispose();
  }
  assert.equal(hashes.size,2);
});

test('2025 Sorento body, axle offsets and four tyre envelopes retain the Taiwan display dimensions',()=>{
  const data=readFileSync(new URL('../assets/showroom/sorento.bin',import.meta.url));
  // Coordinates are tenths of a millimetre. Measure below the mirrors.
  const min=[Infinity,Infinity,Infinity],max=min.map(v=>-v),wheels=new Map();
  for(let i=0;i<data.length;i+=10){
    const p=[0,2,4].map(j=>data.readInt16LE(i+j));
    for(let j=0;j<3;j++){
      if(j===1&&p[2]>=11000)continue;
      min[j]=Math.min(min[j],p[j]);max[j]=Math.max(max[j],p[j]);
    }
    if(data[i+9]!==6)continue;
    const key=(p[0]>0?'front':'rear')+Math.sign(p[1]);
    if(!wheels.has(key))wheels.set(key,[[],[],[]]);
    p.forEach((v,j)=>wheels.get(key)[j].push(v));
  }
  assert.deepEqual(min,[-24075,-9500,0]);
  assert.deepEqual(max,[24075,9500,17000]);
  assert.equal(wheels.size,4);
  for(const [key,[x,y,z]] of wheels){
    const front=key.startsWith('front'),cx=(Math.min(...x)+Math.max(...x))/2;
    assert.ok(Math.abs(cx-(front?14825:-13325))<=.5);
    assert.equal(Math.abs(Math.min(...y)+Math.max(...y)),front?16460:16560);
    assert.equal(Math.max(...y)-Math.min(...y),2350);
    assert.deepEqual([Math.min(...z),Math.max(...z)],[0,7411]);
  }
});

test('a stale APK chassis retries the Sorento from the device once and caches the validated mesh',async t=>{
  const {preloadShowroom}=await import('../src/features/cockpit/showroom.js?apk-fallback');
  const current=readFileSync(new URL('../assets/showroom/sorento.bin',import.meta.url));
  const requests=[];
  t.mock.method(globalThis,'fetch',async url=>{
    requests.push(url);
    if(url==='/assets/showroom/sorento.bin')return new Response(new Uint8Array(3875250));
    if(url==='/cockpit/models/sorento.bin')return new Response(current);
    return new Response(null,{status:404});
  });
  await preloadShowroom();
  await preloadShowroom();
  assert.deepEqual(requests.filter(url=>url.endsWith('/sorento.bin')||url.startsWith('/cockpit/')),
    ['/assets/showroom/sorento.bin','/cockpit/models/sorento.bin']);
});

test('2025 Sorento has black outer lips and ten pairs of machined spoke tips per wheel',()=>{
  const bytes=readFileSync(new URL('../assets/showroom/sorento.bin',import.meta.url));
  const wheels=new Map(),lips=new Set();
  for(let i=0;i<joints.sorento.triangles[0]*30;i+=10){
    const x=bytes.readInt16LE(i),y=bytes.readInt16LE(i+2),z=bytes.readInt16LE(i+4);
    const dx=x-(x>0?14825:-13325),dz=z-3705.5,r=Math.hypot(dx,dz);
    const key=Math.sign(x)+','+Math.sign(y);
    if(Math.abs(y)>9300&&Math.abs(r-2870)<2&&bytes[i+9]!==6){
      assert.equal(bytes[i+9],1,'black outer rim');
      lips.add(key);
    }
    // Sample the diagonal shoulder between the centre cap and the outer lip.
    if(bytes[i+9]!==3||Math.abs(y)<9000||r<1750||r>2450)continue;
    if(!wheels.has(key))wheels.set(key,new Set());
    const sector=Math.atan2(dz,dx)*5/Math.PI;
    const fork=Math.round(sector);
    wheels.get(key).add(2*((fork+10)%10)+(sector>fork?1:0));
  }
  assert.equal(wheels.size,4);
  assert.deepEqual(lips,new Set(wheels.keys()));
  for(const tips of wheels.values())assert.equal(tips.size,20);
});

test('Sorento rim animation respects direction, missing samples and display pauses',()=>{
  const bytes=readFileSync(new URL('../assets/showroom/sorento.bin',import.meta.url));
  const id='sorento',body=createClusterBody();
  const surface={id,height:1.7,data:bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength)};
  const pose=(at,motion)=>body.update(surface,{id},{},null,null,motion,at).material.uniforms.wheelPose.value.toArray();
  const forward={speed:3.7055,steer:30};
  pose(0,forward);
  const [c,s,yawC,yawS]=pose(100,forward);
  assert.ok(Math.abs(c-Math.cos(1))<1e-6&&Math.abs(s-Math.sin(1))<1e-6);
  assert.ok(Math.abs(yawC-Math.cos(Math.PI/6))<1e-6&&Math.abs(yawS-.5)<1e-6);
  assert.deepEqual(pose(200,{speed:forward.speed,reverse:true}),[1,0,1,0]);
  assert.deepEqual(pose(1000,{speed:12,steer:NaN}),[1,0,1,0]);
  pose(1020,{});
  assert.deepEqual(pose(1040,{speed:12}),[1,0,1,0]);
  body.dispose();
});

test('legacy stripes migrate, and paint, finish, graphics and lamps remain independent',()=>{
  assert.deepEqual(paintOptions('stripe',null),{finish:'gloss',livery:'stripe'});
  assert.deepEqual(paintOptions('file','url()'),{finish:'gloss',livery:'none'});
  for(const id of ['sorento','sorento2022','ev6','ev9']){
    const body=createClusterBody(),bytes=readFileSync(new URL('../assets/showroom/'+id+'.bin',import.meta.url));
    const source={id,height:1.7,data:bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength)};
    const mesh=body.update(source,{id},{});
    for(const [index,livery] of liveries.entries()){
      const skin={id,paint:'#897e78',...paintOptions('matte',livery)};
      assert.equal(body.update(source,skin,{brake:true,right:true}),mesh);
      const u=mesh.material.uniforms;
      assert.equal(u.livery.value,index);
      assert.equal(u.finish.value,1);
      assert.deepEqual(u.paint.value.toArray(),[137/255,126/255,120/255]);
      assert.deepEqual(u.lamps.value.toArray(),[1,0,0,1]);
    }
    body.dispose();
  }
});
