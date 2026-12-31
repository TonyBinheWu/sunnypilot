// Marks on the road of the 3D view: stripes while we brake, where others go, a frame around whom we brake for. Display only.
// Same as on the C3X and C4 (reality_scene.py draw_stripes, draw_way and draw_mark).
import {stripeTips} from './overhead.js';
const MOST=1600,AMBER=[1,.69,.18],WAYS=[[.17,.525,.784],[.357,.784,1]]; // quads, colors by day and night
export const STRIPED=.74; // part of the plain path that gives way to the stripes

/** A rectangle with round corners, [along, across]. */
export function slotOutline(half,wide,corner=.6){
  const out=[];
  [[1,1],[-1,1],[-1,-1],[1,-1]].forEach(([a,b],start)=>{for(let i=0;i<4;i++){const t=(start+i/3)*Math.PI/2;out.push([a*(half-corner)+corner*Math.cos(t),b*(wide-corner)+corner*Math.sin(t)]);}});
  return out;
}
const SLOT={offer:[[.184,.498,.91],[.435,.706,1]],go:[[.12,.63,.415],[.31,.878,.627]],wait:[AMBER,AMBER]};
/** The lane that the driver may change to and the outline of a car where one has room. */
function slotQuads(slot,night,out){
  const color=SLOT[slot.phase][night?1:0],rows=slot.lane,k=slot.level,n=rows.length;
  // Distances of the lane count from the camera, the ones of vehicles from the bumper
  for(let i=1;i<n;i++){const [d,a,b]=rows[i-1],[e,p,q]=rows[i];out.push([[[d+1.52,a,.028],[d+1.52,b,.028],[e+1.52,q,.028],[e+1.52,p,.028]],color,(night?.30:.21)*Math.min(1,i/2)*(1-(i-1)/n)*k]);}
  const c=Math.cos(slot.heading),s=Math.sin(slot.heading),at=([r,w])=>[slot.x+c*r-s*w,slot.right+s*r+c*w,.05];
  const outer=slotOutline(2.35,1),inner=slotOutline(2.2,.85),m=outer.length;
  for(let i=1;i<m-1;i++)out.push([[at(inner[0]),at(inner[i]),at(inner[i+1]),at(inner[i+1])],color,.19*k]);
  for(let i=0;i<m;i++){const j=(i+1)%m;out.push([[at(outer[i]),at(outer[j]),at(inner[j]),at(inner[i])],color,.95*k]);}
  for(const w of [-1,1])out.push([[at([.62,w]),at([.62,w*1.22]),at([.44,w*1.22]),at([.44,w])],color,.95*k]);
}

/** Rows of [corners as x, y, height; color; opacity]. actors: {x, y, turn, half, width, line, way, mark, opacity} */
export function markQuads({stripes=null,front=3,at=null,end=0,color=[.3,.59,1],actors=[],slot=null,zones=[],night=false,extra=[]}={}){
  const out=[...extra];
  for(const z of zones)for(const [i,long] of [3.4,2.5,1.6].entries()){ // deeper towards the middle, without an outline of a vehicle
    const p=[[-.8,-1],[-1,-.7],[-1,.7],[-.8,1],[.8,1],[1,.7],[1,-.7],[.8,-1]].map(([a,b])=>[z.x+a*long,z.y+b*.42*long,.04]);
    for(let k=1;k<p.length-1;k+=2)out.push([[p[0],p[k],p[k+1],p[Math.min(k+2,p.length-1)]],AMBER,(.18+.1*i)*z.level]);
  }
  if(slot)slotQuads(slot,night,out);
  if(stripes&&at){
    const far=Math.min(front+40,end);
    for(const tip of stripeTips(stripes,front+.9,far)){
      const thick=.42*stripes.spacing,point=at(tip),side=at(tip-.9),k=(tip-front)/(far-front);
      const opacity=.96*stripes.level*Math.min(1,(tip-front)/1.5)*(1-k*k);
      if(![point,side].every(Number.isFinite)||!(opacity>0))continue;
      for(const s of [-.83,.83])out.push([[[tip,point,.04],[tip-.9,side+s,.04],[tip-.9-thick,side+s,.04],[tip-thick,point,.04]],color,opacity]);
    }
  }
  const quad=(o,turn,r0,r1,w0,w1,z,color,opacity)=>{
    const c=Math.cos(turn),s=Math.sin(turn),p=(r,w)=>[o.x+c*r-s*w,o.y+s*r+c*w,z];
    out.push([[p(r0,w0),p(r0,w1),p(r1,w1),p(r1,w0)],color,opacity]);
  };
  for(const o of actors){
    if(o.line>1.5)for(let d=o.half+.5;d<o.half+o.line;d+=1.8)
      quad(o,o.way,d,Math.min(d+1,o.half+o.line),-.13,.13,.045,WAYS[night?1:0],.9*(1-(d-o.half)/(o.line+1))*o.opacity);
    if(o.mark>.02){
      const a=o.half+.45,b=o.width+.4,t=.2,k=o.mark*o.opacity;
      quad(o,o.turn,-a,a,-b,b,.045,AMBER,.18*k);
      for(const [r0,r1,w0,w1] of [[-a-t,-a,-b-t,b+t],[a,a+t,-b-t,b+t],[-a,a,-b-t,-b],[-a,a,b,b+t]])quad(o,o.turn,r0,r1,w0,w1,.05,AMBER,.92*k);
    }
  }
  return out;
}

export function createMotionMarks(T){
  const g=new T.BufferGeometry();
  g.setAttribute('position',new T.BufferAttribute(new Float32Array(MOST*18),3).setUsage(T.DynamicDrawUsage));
  g.setAttribute('tint',new T.BufferAttribute(new Float32Array(MOST*24),4).setUsage(T.DynamicDrawUsage));
  const mesh=new T.Mesh(g,new T.ShaderMaterial({transparent:true,depthWrite:false,side:T.DoubleSide,
    vertexShader:'attribute vec4 tint;varying vec4 c;void main(){c=tint;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
    fragmentShader:'varying vec4 c;void main(){gl_FragColor=c;}'}));
  mesh.userData.owned=true;mesh.frustumCulled=false;mesh.renderOrder=19;mesh.visible=false;
  return {mesh,update(data){
    const p=g.attributes.position,c=g.attributes.tint;let n=0;
    for(const [corners,color,opacity] of markQuads(data).slice(0,MOST))
      for(const i of [0,1,2,0,2,3]){p.array.set(corners[i],n*3);c.array.set([...color,opacity],n*4);n++;}
    g.setDrawRange(0,n);mesh.visible=n>0;if(n)p.needsUpdate=c.needsUpdate=true;return n/6;
  },dispose(){g.dispose();mesh.material.dispose();}};
}

/** Darker copies of the paint of vehicles that stand at the side. Call restore before anything else looks at the materials. */
export function createDimmer(steps=4){
  const made=new Map();
  function of(material,k,night){
    const key=material.uuid+(night?'n':'d')+k;
    if(!made.has(key)){const copy=material.clone();copy.color.multiplyScalar(1-(night?.45:.30)*k/steps);made.set(key,copy);}
    return made.get(key);
  }
  return {
    apply(node,still,night){
      const k=Math.round((still||0)*steps);if(!k)return;
      node.traverse(part=>{
        if(!part.material?.color||part.userData.bright)return;
        part.userData.bright=part.material;part.material=of(part.material,k,night);
      });
    },
    restore(node){node.traverse(part=>{if(part.userData.bright){part.material=part.userData.bright;delete part.userData.bright;}});},
    dispose(){for(const m of made.values())m.dispose();made.clear();},
  };
}
