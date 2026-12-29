// The tunnel of the C3X and C4 (ui/onroad/scene_tunnel.py) for the cockpit's 3D views: walls, lamps and portals moving past
// with the distance driven. Its place comes from the device, which finds it on the installed map. Display only.
import * as T from 'three';

const HALF=7.2,HEIGHT=5.6,EDGE=4.2,TOP=HALF*.72,FAR=120,BACK=-16,RINGS=68,BENDS=32; // m
const SECTION=[[-HALF,0],[-HALF,1],[-HALF,1.35],[-HALF,EDGE],[-HALF*.8,5.2],[-TOP,HEIGHT],[TOP,HEIGHT],[HALF*.8,5.2],[HALF,EDGE],[HALF,1.35],[HALF,1],[HALF,0]];
// Sides of a ring and what they are: 0 wall, 1 reflecting band, 2 slope, 3 slope with the lamps, 4 ceiling, 5 floor
const PARTS=[0,1,0,2,3,4,3,2,0,1,0,5];
const clamp=(n,a,b)=>Math.max(a,Math.min(b,n)),finite=Number.isFinite;

/** Keeps the tunnel at its place on the road between two answers of the device. */
export function createTunnelMotion(){
  let start=0,end=0,shown=false,dark=false,travel=0,low=0,last=null;
  return (light,speed,at)=>{
    const dt=last===null?0:clamp((at-last)/1000,0,.25),moved=Math.max(0,finite(speed)?speed:0)*dt;last=at;travel=(travel+moved)%1200;
    const span=light?.span;
    if(light){ // a late answer keeps what was there
      dark=light.outside===true;
      if(!Array.isArray(span)||!span.every(finite))shown=false;
      else if(!shown||Math.abs(span[0]-start)>40&&span[0]>-30){[start,end]=span;shown=true;}
      else{const k=1-Math.exp(-dt/.4);start+=span[0]-start>0?(span[0]-start)*k:Math.max(span[0]-start,-moved-40*dt);end+=(span[1]-end)*k;}
    }else if(shown){start-=moved;end-=moved;}
    const goal=shown&&start<6&&end>4?1:0;low+=clamp(goal-low,-dt/1.2,dt/1.2);
    if(!shown&&!low)return null;
    return {shown,dark,start,end,travel,low:low*low*(3-2*low)};
  };
}

/** The view comes down below the ceiling. low: 0 outside, 1 inside. */
export function belowCeiling(spec,low,portrait=false){
  if(!(low>0))return spec;
  const mix=(a,b)=>a.map((v,i)=>v+(b[i]-v)*low),away=portrait?-15:-12.5;
  return {...spec,position:mix(spec.position,[away,0,4.3]),target:mix(spec.target,[8,0,portrait?1.4:1.1])};
}

export function createTunnel(){
  const group=new T.Group(),place=[],part=[],index=[];
  PARTS.forEach((kind,side)=>{
    const a=SECTION[side],b=SECTION[(side+1)%SECTION.length],first=place.length/3;
    for(let i=0;i<RINGS;i++)for(const [y,h] of [a,b]){place.push(i/(RINGS-1),y,h);part.push(kind);}
    for(let i=0;i<RINGS-1;i++){const n=first+2*i;index.push(n,n+1,n+3,n,n+3,n+2);}
  });
  const uniforms={near:{value:0},far:{value:1},travel:{value:0},bend:{value:new Float32Array(BENDS)},alpha:{value:1}};
  const bent=`uniform float near,far,bend[${BENDS}];
    float shift(float x){float at=clamp(x/${FAR}.*${BENDS-1}.,0.,${BENDS-1}.);int i=int(min(floor(at),${BENDS-2}.));return mix(bend[i],bend[i+1],at-float(i));}`;
  const geometry=new T.BufferGeometry();
  geometry.setAttribute('position',new T.Float32BufferAttribute(place,3));geometry.setAttribute('part',new T.Float32BufferAttribute(part,1));geometry.setIndex(index);
  const walls=new T.Mesh(geometry,new T.ShaderMaterial({side:T.DoubleSide,uniforms,
    vertexShader:`${bent} attribute float part;varying float kind,x;
      void main(){x=mix(near,far,position.x*position.x*.55+position.x*.45);kind=part;gl_Position=projectionMatrix*modelViewMatrix*vec4(x,position.y+shift(x),position.z,1.);}`,
    fragmentShader:`uniform float travel,alpha;varying float kind,x;
      vec3 c(int v){return vec3(float(v>>16&255),float(v>>8&255),float(v&255))/255.;}
      void main(){
        float lamp=.5+.5*cos((x+travel)/12.*6.28318),light=.30+.55*lamp,fog=clamp((x-8.)/70.,0.,1.);int k=int(kind+.5);
        vec3 wall=mix(mix(c(0x1C2831),c(0x8FA3AE),light),c(0x151E25),fog),roof=mix(mix(c(0x141C23),c(0x55656F),light),c(0x10171D),fog),slope=mix(wall,roof,.5);
        vec3 shown=k==0?wall:k==1?mix(mix(c(0x35515A),c(0xD9F4EC),light),c(0x22343A),fog):k==2?slope:k==4?roof:mix(c(0x222C34),c(0x3A4750),light);
        if(k==3)shown=mix(slope,mix(c(0xFFF0C4),c(0x6E6A58),fog),smoothstep(.52,.62,lamp));
        gl_FragColor=vec4(shown,alpha);
      }`}));
  walls.frustumCulled=false;walls.renderOrder=-3;walls.userData.owned=true;group.add(walls);
  // One plate across the road: the end seen from inside, or the hill with its entrance
  const plate=outline=>{
    const shape=new T.Shape(outline.map(([y,h])=>new T.Vector2(y,h))),g=new T.ShapeGeometry(shape),p=g.attributes.position;
    for(let i=0;i<p.count;i++)p.setXYZ(i,0,p.getX(i),p.getY(i));
    const m=new T.Mesh(g,new T.MeshBasicMaterial({side:T.DoubleSide,fog:false}));m.frustumCulled=false;m.renderOrder=-3;m.userData.owned=true;group.add(m);return m;
  };
  const bore=[[-HALF,0],[-HALF,EDGE],[-TOP,HEIGHT],[TOP,HEIGHT],[HALF,EDGE],[HALF,0]];
  const around=outline=>[...outline,...bore.slice().reverse()];
  const ridge=[];for(let i=0;i<=24;i++){const y=-120+10*i;ridge.push([y,(HEIGHT+8.4)*Math.max(0,Math.cos(y/120*Math.PI/2))**.8]);}
  const out=plate(bore),hill=plate(around(ridge)),face=plate(around([[-10.5,0],[-10.5,HEIGHT+2],[10.5,HEIGHT+2],[10.5,0]]));
  const fade=(m,k)=>{m.material.opacity=k;m.material.transparent=k<1;m.material.depthWrite=k===1;m.visible=k>0;};
  const shiftAt=x=>{const b=uniforms.bend.value,at=clamp(x/FAR*(BENDS-1),0,BENDS-1),i=Math.min(Math.floor(at),BENDS-2);return b[i]+(b[i+1]-b[i])*(at-i);};
  return {group,
    /** tunnel: from createTunnelMotion(). path: the planned way of the model. Returns whether something is drawn. */
    update(tunnel,path,{night=false}={}){
      const near=tunnel?.shown?Math.max(tunnel.start,BACK):Infinity,far=tunnel?.shown?Math.min(tunnel.end,FAR):-Infinity;
      group.visible=far>near;if(!group.visible)return false;
      const b=uniforms.bend.value,xs=path?.x||[],ys=path?.y||[];b.fill(0);
      for(let i=0,k=1;i<BENDS&&xs.length>1;i++){
        const x=i*FAR/(BENDS-1);while(k<xs.length-1&&xs[k]<x)k++;
        const y=ys[k-1]+(ys[k]-ys[k-1])*clamp((x-xs[k-1])/(xs[k]-xs[k-1]||1),0,1);b[i]=finite(y)?clamp(y,-60,60):0;
      }
      uniforms.near.value=near;uniforms.far.value=far;uniforms.travel.value=tunnel.travel;
      // Close to its end the road behind it appears, then the walls stay behind
      fade(walls,clamp((tunnel.end+11)/13,0,1));uniforms.alpha.value=walls.material.opacity;fade(out,clamp(night===tunnel.dark?(tunnel.end-6)/22:tunnel.end/4,0,1));
      out.position.set(far,shiftAt(far),0);out.material.color.set(tunnel.end>=FAR?'#10171d':tunnel.dark?'#1a2b3c':'#ddebf2');
      const outside=tunnel.start>BACK,grown=clamp((110-tunnel.start)/35,.05,1);hill.visible=face.visible=outside;
      if(outside){
        for(const [m,color,lift] of [[hill,night?'#24322c':'#a9bbb0',0],[face,night?'#3b4750':'#c4ccd0',-.05]]){
          m.position.set(near+lift,shiftAt(near),0);m.material.color.set(color);
        }
        // Rises with the distance. Its opening keeps the size of the tunnel
        fade(hill,grown);fade(face,grown);
      }
      return true;
    },
    dispose(){geometry.dispose();walls.material.dispose();for(const m of [out,hill,face]){m.geometry.dispose();m.material.dispose();}group.clear();}};
}
