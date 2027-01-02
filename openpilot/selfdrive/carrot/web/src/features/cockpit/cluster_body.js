import {frontLampLevels} from './vehicle_lamps.js';
import joints from './sorento_parts.json' with {type:'json'};
import * as T from 'three';
import {buildParkedParts} from './parked_parts.js';
import {showroomFragment,finishes,validMesh,liveryIndex,withFrontGuides} from './showroom.js';
import {bodySize,wrapValues} from './wrap.js';

// The asset uses +Y left. The driving scene accepts sensor coordinates (+Y right)
// then mirrors the world once. Keep material and lamp tests in the asset basis.
const vertexShader=`
precision highp float;
uniform mat4 modelViewMatrix,projectionMatrix;
in vec3 position, normal;
in float slot,joint;
uniform mat4 joints[8];
uniform bool facelift;
uniform vec4 wheelPose;
out vec3 n,p;
flat out int m;
void main(){
  p=position*vec3(1.,-1.,1.);
  mat4 hinge=joints[int(joint)];
  vec3 mirror=vec3(1.,-1.,1.);
  n=mirror*(mat3(hinge)*(normal*mirror));
  m=int(slot);
  vec3 pos=position;
  if(facelift){
    bool front=p.x>0.;
    vec3 hub=vec3(front?1.4825:-1.3325,sign(p.y)*(front?.823:.828),.37055);
    vec3 q=p-hub;
    // Rotate in asset space. Keep p in the bind pose for the finish masks.
    if(m==6 || (abs(p.y)>.70 && length(q.xz)<.291)){
      mat2 roll=mat2(wheelPose.x,-wheelPose.y,wheelPose.y,wheelPose.x);
      q.xz=roll*q.xz;
      n.xz=roll*n.xz;
      if(front){
        mat2 yaw=mat2(wheelPose.z,wheelPose.w,-wheelPose.w,wheelPose.z);
        q.xy=yaw*q.xy;
        n.xy=yaw*n.xy;
      }
      pos=(q+hub)*mirror;
    }
  }
  gl_Position=projectionMatrix*modelViewMatrix*hinge*vec4(pos,1.);
}`;

function makeMesh(surface){
  const bytes=new DataView(withFrontGuides(surface.data,surface.id)),count=bytes.byteLength/10;
  const positions=new Float32Array(3*count),normals=new Float32Array(3*count),slots=new Uint8Array(count);
  for(let i=0;i<count;i++){
    for(let j=0;j<3;j++){
      positions[3*i+j]=bytes.getInt16(10*i+2*j,true)*(j===1?-.0001:.0001);
      normals[3*i+j]=bytes.getInt8(10*i+6+j)/127;
    }
    slots[i]=bytes.getUint8(10*i+9);
  }
  const geometry=new T.BufferGeometry();
  geometry.setAttribute('position',new T.BufferAttribute(positions,3));
  geometry.setAttribute('normal',new T.BufferAttribute(normals,3));
  geometry.setAttribute('slot',new T.BufferAttribute(slots,1));
  const joint=new Uint8Array(count);
  let start=0;
  joints[surface.id]?.triangles.forEach((length,bone)=>{
    joint.fill(bone,start,start+3*length);
    start+=3*length;
  });
  geometry.setAttribute('joint',new T.BufferAttribute(joint,1));
  const material=new T.RawShaderMaterial({
    glslVersion:T.GLSL3,vertexShader,fragmentShader:showroomFragment.replace('#version 300 es',''),
    side:T.DoubleSide,uniforms:{
      frontLight:{value:new T.Vector3()},
      wheelPose:{value:new T.Vector4(1,0,1,0)},
      joints:{value:Array.from({length:8},()=>new T.Matrix4())},
      eye:{value:new T.Vector3(-1,0,.42).normalize()},paint:{value:new T.Vector3()},
      facelift:{value:surface.id==='sorento'},tailOn:{value:false},
      finish:{value:0},livery:{value:0},roof:{value:surface.height},sorento:{value:Object.hasOwn(joints,surface.id)},lamps:{value:new T.Vector4()},
      wrapOn:{value:0},wrapPattern:{value:0},wrapFilm_:{value:0},wrapGlass:{value:0},wrapBody:{value:new T.Vector3(...(surface.body||bodySize(surface.data)))},
      wrapSecond:{value:new T.Vector3()},wrapAccent:{value:new T.Vector3()},wrapRoof:{value:new T.Vector3()},wrapRims:{value:new T.Vector3()},
    },
  });
  return new T.Mesh(geometry,material);
}

export function createClusterBody(){
  let mesh=null,source=null,rig=null,base=null,spin=0,lastAt=null;
  function dispose(){
    if(rig&&rig.geometry!==base)rig.geometry.dispose();
    base?.dispose();rig=base=null;
    mesh?.material.dispose();
    mesh=null;source=null;spin=0;lastAt=null;
  }
  function update(surface,skin,lamps,camera=null,parts=null,motion={},at=null){
    if(!surface || surface.id!==skin?.id || !validMesh(surface.data,surface.id)){dispose();return null;}
    if(source!==surface.data){
      dispose();mesh=makeMesh(surface);source=surface.data;base=mesh.geometry;
    }
    const uniforms=mesh.material.uniforms,hex=skin.paint||'#e7edf4';
    if(Object.hasOwn(joints,skin.id)||(parts&&Object.values(parts).some(v=>v>0))){
      rig??=buildParkedParts(base,skin.id);
      rig.update(parts||{});
      uniforms.joints.value=rig.matrices;
      mesh.geometry=rig.geometry;
    }else mesh.geometry=base;
    if(uniforms.facelift.value){
      const {speed,reverse,steer}=motion;
      const moving=Number.isFinite(speed)&&Number.isFinite(at);
      if(moving&&lastAt!==null&&at>=lastAt&&at-lastAt<250){
        // Speed in m/s, time in ms and tyre radius in mm.
        spin=(spin+Math.abs(speed)*(reverse?-1:1)*(at-lastAt)/370.55)%(2*Math.PI);
      }
      lastAt=moving?at:null;
      const yaw=Number.isFinite(steer)&&Math.abs(steer)<=60?steer*Math.PI/180:0;
      uniforms.wheelPose.value.set(Math.cos(spin),Math.sin(spin),Math.cos(yaw),Math.sin(yaw));
    }
    if(camera)uniforms.eye.value.copy(camera).normalize();
    uniforms.paint.value.set(...[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)/255));
    uniforms.finish.value=Math.max(0,finishes.indexOf(skin.finish));
    uniforms.livery.value=liveryIndex(skin);
    if(mesh.userData.wrap!==(skin.wrap||null)){
      mesh.userData.wrap=skin.wrap||null;
      for(const [name,value] of Object.entries(wrapValues(skin.wrap)))if(Array.isArray(value))uniforms[name].value.fromArray(value);else uniforms[name].value=value;
    }
    uniforms.tailOn.value=lamps.tail===true;
    uniforms.frontLight.value.fromArray(frontLampLevels(lamps));
    uniforms.lamps.value.set(lamps.brake?1:lamps.tail ? .32 : 0,lamps.lowBeam||lamps.highBeam?1:0,lamps.left?1:0,lamps.right?1:0);
    return mesh;
  }
  return {update,dispose};
}
