import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {finishValue,showroomModels,validMesh} from '../src/features/cockpit/showroom.js';
import {resolveVehicleSkin} from '../src/features/cockpit/vehicle.js';

test('each Taiwan showcase ID resolves to a bounded local triangle mesh with paintable surfaces',()=>{
  const names=['ev6','ev9','sorento','carnival','sportage','picanto','stonic','k2500','staria','stariavan','stariacamper','palisade','kona','inster','venue','santafe','mufasa','tucson','tucsonpremium','custin','porter2','ioniq5n','qt500','ioniq5'];
  assert.deepEqual(Object.keys(showroomModels).sort(),names.sort());
  for(const id of names){
    assert.equal(resolveVehicleSkin({CarName:'KIA '+id}).id,id);
    const data=readFileSync(new URL('../assets/showroom/'+id+'.bin',import.meta.url));
    assert.ok(validMesh(data.buffer.slice(data.byteOffset,data.byteOffset+data.length)));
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
