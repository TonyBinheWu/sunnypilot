// Bake the remaining cockpit skins and observation icons ahead of packaging.
// Each record is position (mm), normal, sRGB, material slot. No executable content.
import {writeFileSync} from 'node:fs';
import {Color} from 'three';
import {VEHICLE_SKINS} from './src/features/cockpit/vehicle.js';
import {showroomModels} from './src/features/cockpit/showroom.js';
import {createSceneModels} from './src/features/drive/contents/vision/hud/scene_3d_models.js';
import {ANIMALS,IMAGE_ONLY_CLASSES} from './src/features/drive/contents/vision/hud/object_classes.js';

const models=createSceneModels(),chunks=[Buffer.from('FSC1')];
const color=new Color();
function add(name,node,alternate){
  const {position,normal,color:paint}=node.children[0].geometry.attributes;
  const black=alternate?.children[0].geometry.attributes.color;
  const count=position.count,bytes=Buffer.alloc(36+count*13);
  if(name.length>=32 || count%3 || !count)throw Error(name);
  bytes.write(name,0);bytes.writeUInt32LE(count,32);
  for(let i=0;i<count;i++){
    const at=36+i*13;
    for(let k=0;k<3;k++){
      bytes.writeInt16LE(Math.round(position.array[3*i+k]*1000),at+k*2);
      bytes.writeInt8(Math.round(normal.array[3*i+k]*127),at+6+k);
    }
    const rgb=color.fromBufferAttribute(paint,i).getHex();
    bytes.writeUIntBE(rgb,at+9,3);
    if(black){
      const coated=black.getX(i)!==paint.getX(i);
      bytes[at+12]=coated?1:rgb===0x912f3b?2:rgb===0x65513b?(position.getY(i)<0?3:4):rgb===0x4a5663?5:0;
    }
  }
  chunks.push(bytes);
}
for(const skin of Object.values(VEHICLE_SKINS)){
  if(skin.id==='generic'||Object.hasOwn(showroomModels,skin.id))continue;
  const sample=paint=>models.get('ego',{skin:{...skin,paint}});
  add('ego/'+skin.id,sample('#ffffff'),sample('#000000'));
}
for(const kind of [...ANIMALS,...IMAGE_ONLY_CLASSES,'crosswalk'])add(kind,models.get(kind));
models.dispose();
const output=Buffer.concat(chunks);
writeFileSync(new URL('assets/scene-extras-v1.bin',import.meta.url),output);
console.log(chunks.length-1,'templates,',output.length,'bytes');
