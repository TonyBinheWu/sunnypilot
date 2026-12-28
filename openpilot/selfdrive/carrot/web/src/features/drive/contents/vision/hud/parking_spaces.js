// Painted parking spaces the device found, on the ground of the 3D scene. Presentation only.
import {parkingOutline} from './road_scene_style.js';

const MOST=24,CAMERA=1.52,FRONT=2.35; // m: the camera behind the front bumper, the bumper from the middle of the drawn car
const COLORS={nearest:{day:'#2f6bff',night:'#3f7bff',fill:.34,line:1},marked:{day:'#6f767d',night:'#9aa3ab',fill:.14,line:.85},taken:{day:'#8b9298',night:'#6d757d',fill:.07,line:.5}};
const finite=corner=>Array.isArray(corner)&&corner.length===2&&corner.every(Number.isFinite);

/** Corners from the camera to where they lie beside the drawn car. */
export const spaceCorners=(corners,ego=1)=>Array.isArray(corners)&&corners.length===4&&corners.every(finite)?corners.map(([x,y])=>[x-CAMERA+FRONT*ego,y]):null;

export function createParkingSpaces(T,doc){
  const group=new T.Group(),nodes=[];let sign=null;
  function node(i){
    while(nodes.length<=i){
      const surface=(count,order)=>{
        const g=new T.BufferGeometry();g.setAttribute('position',new T.BufferAttribute(new Float32Array(count*3),3).setUsage(T.DynamicDrawUsage));
        const m=new T.Mesh(g,new T.MeshBasicMaterial({side:T.DoubleSide,transparent:true,depthWrite:false}));m.userData.owned=true;m.frustumCulled=false;m.renderOrder=order;group.add(m);return m;
      };
      nodes.push({fill:surface(6,.5),line:surface(24,.6)});
    }
    return nodes[i];
  }
  function marker(){
    if(sign)return sign;
    const face=doc.createElement('canvas');face.width=face.height=96;const c=face.getContext('2d');
    if(c){c.fillStyle='#2f6bff';c.beginPath();c.arc(48,48,46,0,2*Math.PI);c.fill();c.fillStyle='#fff';c.font='bold 62px system-ui';c.textAlign='center';c.textBaseline='middle';c.fillText('P',48,51);}
    const map=new T.CanvasTexture(face);map.colorSpace=T.SRGBColorSpace;
    sign=new T.Sprite(new T.SpriteMaterial({map,depthTest:false,depthWrite:false}));sign.renderOrder=24;sign.scale.set(1.35,1.35,1);group.add(sign);return sign;
  }
  return {group,update(spaces,{night=false,ego=1}={}){
    let used=0,nearest=null;
    for(const space of (spaces||[]).slice(0,MOST)){
      const corners=spaceCorners(space?.corners,ego);if(!corners)continue;
      const {fill,line}=node(used),style=COLORS[space.state]||COLORS.marked,color=night?style.night:style.day;
      if(!parkingOutline(corners,line.geometry.attributes.position.array))continue;
      fill.geometry.attributes.position.array.set([0,1,2,0,2,3].flatMap(i=>[...corners[i],.03]));
      for(const [mesh,opacity] of [[fill,style.fill],[line,style.line]]){mesh.geometry.attributes.position.needsUpdate=true;mesh.material.color.set(color);mesh.material.opacity=opacity;mesh.visible=true;}
      if(space.state==='nearest')nearest=corners;
      used++;
    }
    for(let i=used;i<nodes.length;i++)nodes[i].fill.visible=nodes[i].line.visible=false;
    if(nearest){const s=marker();s.visible=true;s.position.set(nearest.reduce((a,p)=>a+p[0],0)/4,nearest.reduce((a,p)=>a+p[1],0)/4,1.6);}else if(sign)sign.visible=false;
    return used;
  },dispose(){for(const n of nodes)for(const m of [n.fill,n.line]){m.geometry.dispose();m.material.dispose();}nodes.length=0;sign?.material.map.dispose();sign?.material.dispose();sign=null;group.clear();}};
}
