// Walls of a bridge and zebra crossings of the map in the cockpit's 3D view, as on the C3X and C4 (ui/onroad/scene_facts.py).
// Their place comes from the device. Display only.
import * as T from 'three';

const NEAR=-16,FAR=120,STEPS=22,WALL=1.05,RAIL=.14,DEEP=.35,BAR=.45,GAP=.55,LONG=3.2,BARS=18,ZEBRAS=3; // m
const clamp=(n,a,b)=>Math.max(a,Math.min(b,n)),finite=Number.isFinite;
const PROFILE=[[0,0,WALL],[0,WALL,WALL+RAIL],[DEEP,WALL+RAIL,WALL+RAIL]];

function lateral(path,x){
  const xs=path?.x||[],ys=path?.y||[];if(xs.length<2)return 0;
  let k=1;while(k<xs.length-1&&xs[k]<x)k++;
  const y=ys[k-1]+(ys[k]-ys[k-1])*clamp((x-xs[k-1])/(xs[k]-xs[k-1]||1),0,1);return finite(y)?clamp(y,-60,60):0;
}

export function createRoadFacts(){
  const group=new T.Group(),surfaces=[];
  const add=(count,order)=>{
    const g=new T.BufferGeometry(),m=new T.Mesh(g,new T.MeshBasicMaterial({vertexColors:true,side:T.DoubleSide}));
    g.setAttribute('position',new T.BufferAttribute(new Float32Array(count*18),3).setUsage(T.DynamicDrawUsage));
    g.setAttribute('color',new T.BufferAttribute(new Float32Array(count*18),3).setUsage(T.DynamicDrawUsage));
    m.frustumCulled=false;m.renderOrder=order;m.userData.owned=true;m.visible=false;group.add(m);surfaces.push(m);return m;
  };
  const walls=add(2*PROFILE.length*STEPS,-1),paint=add(ZEBRAS*BARS,-1.5),shade=new T.Color(),fog=new T.Color();
  const fill=mesh=>{
    const p=mesh.geometry.attributes.position,c=mesh.geometry.attributes.color;let n=0;
    return {quad(a,b,d,e,color){for(const v of [a,b,d,a,d,e]){p.setXYZ(n,...v);c.setXYZ(n,color.r,color.g,color.b);n++;}},
      done(){mesh.geometry.setDrawRange(0,n);p.needsUpdate=c.needsUpdate=true;mesh.visible=n>0;}};
  };
  return {group,
    /** facts: bridge [start, end, how far it is up, left, right] and zebras [m] as from the device. Returns whether something is drawn. */
    update(facts,path,{night=false}={}){
      const bridge=facts?.bridge,out=fill(walls);
      if(Array.isArray(bridge)&&bridge.length===5&&bridge.every(finite)&&bridge[2]>0){
        const near=Math.max(bridge[0],NEAR),far=Math.min(bridge[1],FAR);fog.set(night?'#15191d':'#d5dbdf');
        const colors=night?['#3a4650','#5b6a76','#6d7d8a']:['#aeb8c0','#7d8a95','#93a0aa'];
        for(let i=0;far>near&&i<STEPS;i++){
          const at=t=>near+(far-near)*(t*t*.6+t*.4),a=at(i/STEPS),b=at((i+1)/STEPS),ya=lateral(path,a),yb=lateral(path,b);
          for(const [side,edge] of [[-1,bridge[3]],[1,bridge[4]]])PROFILE.forEach(([deep,low,high],k)=>{
            const inner=k===2?edge:edge+side*deep,outer=edge+side*deep;shade.set(colors[k]).lerp(fog,clamp(a/FAR,0,.75));
            out.quad([a,ya+inner,low*bridge[2]],[a,ya+outer,high*bridge[2]],[b,yb+outer,high*bridge[2]],[b,yb+inner,low*bridge[2]],shade);
          });
        }
      }
      out.done();
      const lines=fill(paint);shade.set(night?'#aeb8c0':'#fdfefe');
      for(const z of (Array.isArray(facts?.zebras)?facts.zebras:[]).filter(finite).slice(0,ZEBRAS)){
        const left=Math.max(finite(bridge?.[3])?bridge[3]:facts.sides?.[0]??-6.5,-9)+.3,right=Math.min(finite(bridge?.[4])?bridge[4]:facts.sides?.[1]??6.5,9)-BAR,y0=lateral(path,z);
        for(let i=0,y=left;i<BARS&&y<right;i++,y+=BAR+GAP)lines.quad([z-LONG/2,y0+y,.04],[z+LONG/2,y0+y,.04],[z+LONG/2,y0+y+BAR,.04],[z-LONG/2,y0+y+BAR,.04],shade);
      }
      lines.done();group.visible=walls.visible||paint.visible;return group.visible;
    },
    dispose(){for(const m of surfaces){m.geometry.dispose();m.material.dispose();}group.clear();}};
}

/** The one thing the map tells about the road ahead, in words for tr(). */
export const HINT_WORDS=Object.freeze({elevated:'高架 剩 ',bridge:'橋 剩 ',camera:'',rail:'',rough:'',exit:''});
export const HINT_ICONS=Object.freeze({
  elevated:'M0 17h24M3 17v6M21 17v6M2 17q10-15 20 0M12 9v8',bridge:'M0 17h24M3 17v6M21 17v6M2 17q10-15 20 0M12 9v8',
  exit:'M6 23V2M6 17q0-8 14-9M15 3l6 5-5 6',camera:'M2 6h14v10H2zM16 11l6-5v10zM9 16v7',rail:'M3 4l18 16M21 4L3 20',
  rough:'M0 18q3-6 6 0t6 0 6 0 6 0M5 8v.1M12 5v.1M19 9v.1'});
export function roadHint(hint){
  if(!hint||!Object.hasOwn(HINT_ICONS,hint.kind)||!finite(hint.distance))return null;
  return {kind:hint.kind,distance:hint.distance,name:hint.kind==='exit'&&typeof hint.name==='string'?hint.name.slice(0,14):'',
    limit:hint.kind==='camera'&&hint.limit>0?hint.limit:null,lanes:/^[012]{2,7}$/.test(hint.lanes||'')?hint.lanes:''};
}
