import * as T from 'three';

// Raw buffers are shared for the lifetime of this cockpit page, not persisted
// across APK upgrades. Only packer-defined names and bounded triangles are read.
export function unpackTemplates(bytes){
  if(bytes.byteLength>4*1024*1024)throw Error('Oversize templates');
  const data=new DataView(bytes);
  if(data.getUint32(0)!==0x46534331)throw Error('Invalid scene pack');
  const templates=new Map();
  for(let i=4;i<data.byteLength;){
    const name=String.fromCharCode(...new Uint8Array(bytes,i,32)).split('\0')[0];
    const count=data.getUint32(i+32,true);
    i+=36;
    if(!/^(ego\/)?[a-z0-9 ]{1,24}$/.test(name)||templates.has(name)||count===0||count%3||i+count*13>data.byteLength)
      throw Error('Invalid model record');
    templates.set(name,{data,offset:i,count});
    i+=count*13;
  }
  return templates;
}

const loads=new WeakMap();
export function preloadTemplates(target,doc){
  if(!target.fetch||!doc.baseURI)return Promise.resolve(null);
  if(!loads.has(target)){
    const request=target.fetch(new URL('assets/scene-extras-v1.bin',doc.baseURI),{cache:'no-cache'})
      .then(r=>{if(!r.ok)throw Error();return r.arrayBuffer();})
      .then(unpackTemplates).catch(()=>{loads.delete(target);return null;});
    loads.set(target,request);
  }
  return loads.get(target);
}

export function templateGeometry(record,skin,lamps={}){
  const {data,offset,count}=record;
  const p=new Float32Array(3*count),n=new Float32Array(3*count),c=new Float32Array(3*count);
  const light=new Float32Array(count),rgb=new T.Color(),paint=new T.Color(skin?.paint||'#e7edf4');
  const active=[0,0,lamps.brake?0xff343d:0,lamps.left?0xffb126:0,lamps.right?0xffb126:0,lamps.lowBeam||lamps.highBeam?0xf4f9ff:0];
  for(let i=0;i<count;i++){
    const at=offset+i*13;
    for(let k=0;k<3;k++){
      p[i*3+k]=data.getInt16(at+2*k,true)*.001;
      n[i*3+k]=data.getInt8(at+6+k)/127;
    }
    const slot=data.getUint8(at+12),lamp=active[slot];
    rgb.setHex(lamp||(data.getUint32(at+9)>>>8));
    if(slot===1)rgb.multiply(paint);
    rgb.toArray(c,i*3);light[i]=lamp?1:0;
  }
  const buffer=new T.BufferGeometry();
  for(const [attr,values] of [['position',p],['normal',n],['color',c],['formosaLamp',light]])
    buffer.setAttribute(attr,new T.BufferAttribute(values,attr==='formosaLamp'?1:3));
  return buffer;
}
