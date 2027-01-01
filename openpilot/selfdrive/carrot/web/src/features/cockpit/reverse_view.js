// The view while the car backs up: what the cameras saw before stays on the ground, everything else is marked as unknown. Display only.
// There is no camera behind us in this picture. The car's own parking sensors have six zones without a distance, so nothing here says that a place is free.
import {spaceCorners} from '../drive/contents/vision/hud/parking_spaces.js';

const clamp=(n,a,b)=>Math.max(a,Math.min(b,n)),finite=Number.isFinite,smooth=t=>t*t*(3-2*t);
export const SIZE=48,STEP=.5;         // cells and m of the ground that the device tells
const WAY=.9,CONFIRM=.25,STAY=20;     // s to open the view, in reverse before it opens, in park before the car itself is shown
const GAP=3;                          // s without the car's state
const REAR=-2.35,AXLE=-1.45,HALF=.95,BACK=5; // m: bumper and rear axle from the middle of the drawn car, half its width, how far the way is drawn
const MOST=38;                        // degrees that wheels can turn

export function createReverseView(){
  let way=0,since=0,on=false,parked=0,gap=0;
  return {
    /** car: a valid carState or null. Returns 0 to 1. */
    update(car,dt,{reduced=false}={}){
      if(car){
        gap=0;
        const gear=car.gearShifter;
        since=gear==='reverse'?since+dt:0;parked=on&&gear==='park'?parked+dt:0;
        if(since>=CONFIRM)on=true;else if(gear!=='reverse'&&(gear!=='park'||parked>=STAY))on=false;
      }else if((gap+=dt)>GAP)on=false;
      way=clamp(way+(on?1:-1)*(reduced?1:dt/WAY),0,1);
      return smooth(way);
    },
    /** The picture of the parked car waits while this one is shown. */
    get shown(){return on||way>0;},
    get moving(){return way>0&&way<1;},
    reset(){way=since=parked=gap=0;on=false;},
  };
}

/** Where the two sides of the car go when it backs up with the wheels as they are now: two lines of [x, y to the right] from the middle of the car. */
export function reverseWay(angle,steering,ego=1){
  if(!finite(angle)||!Array.isArray(steering)||steering.length!==2||!steering.every(n=>finite(n)&&n>0))return [];
  const [ratio,base]=steering,bend=Math.tan(clamp(angle/ratio,-MOST,MOST)*Math.PI/180)/base; // 1/m to the left
  return [-HALF,HALF].map(side=>Array.from({length:21},(_,i)=>{
    const s=-BACK*i/20,turn=bend*s,px=(REAR-AXLE)*ego,py=-side*ego; // py to the left
    const x=Math.abs(bend)<1e-5?s:Math.sin(turn)/bend,y=Math.abs(bend)<1e-5?0:(1-Math.cos(turn))/bend;
    return [AXLE*ego+x+px*Math.cos(turn)-py*Math.sin(turn),-(y+px*Math.sin(turn)+py*Math.cos(turn))];
  }));
}

// The six zones of the parking sensors lie around the two bumpers: three bands each, more of them the nearer something is. Not to scale.
const CORNER=.55,FIRST=.22,BAND=.46,NEXT=.6,PARTS=10,WHERE=['左前','前方','右前','左後','後方','右後'],AWAY=['','約 120 公分內','約 60 公分內','30 公分內'];
/** One band as a strip of pairs [x, y to the right], inner and outer edge. zone 0 to 5, band 0 is next to the car. */
export function sensorBand(zone,band,ego=1,wider=0){
  const front=zone<3?1:-1,side=zone%3-1,near=FIRST+band*NEXT,middle=HALF-CORNER+wider;
  return Array.from({length:PARTS+1},(_,i)=>{
    const t=i/PARTS;
    return [near,near+BAND].map(d=>{
      if(!side)return [front*(-REAR+d)*ego,(t*2-1)*(middle-.02)*ego];
      const a=.1+t*1.15;
      return [front*(-REAR-CORNER+(CORNER+d)*Math.cos(a))*ego,side*(middle+(CORNER+d)*Math.sin(a))*ego];
    });
  });
}
/** A line beside our car, where a vehicle is very close to it. side: -1 left, 1 right. The same as on the device, ui/near_car.py. */
export function sideLine(side,ego=1){
  return Array.from({length:13},(_,i)=>{const t=i/12,bow=HALF+.24+.2*Math.sin(Math.PI*t);return [0,.17].map(d=>[2.15*(t*2-1)*ego,side*(bow+d)*ego]);});
}
/** Fades what is close to our car in and out. */
export function createNearFade(){
  const FADE=.25,now={zones:null,level:0,sides:[0,0]},go=(value,on,step)=>clamp(value+(on?step:-step),0,1);
  return {update(near,dt){
    const step=dt/FADE;if(near?.zones)now.zones=near.zones;
    now.level=go(now.level,!!near?.zones,step);now.sides=now.sides.map((v,i)=>go(v,near?.sides?.[i]===true,step));
    return now.level>0||now.sides.some(v=>v>0)?now:null;
  }};
}
/** The nearest of what the sensors tell in words, null when they see nothing or are off. */
export function sensorWords(zones){
  const top=zones?Math.max(...zones):0;
  return top?{level:top,where:WHERE.filter((_,i)=>zones[i]===top).slice(0,2),away:AWAY[top]}:null;
}

/** Behind us no space is called free: only what stands in it is told. */
export const plainSpaces=spaces=>spaces.map(space=>space.state==='taken'?space:{...space,state:'marked'});

/** {bits, pose} of the device to one byte a cell. Null when it is not what we expect. */
export function readSeen(value){
  if(typeof value?.bits!=='string'||!Array.isArray(value.pose)||value.pose.length!==3||!value.pose.every(finite))return null;
  let raw;try{raw=atob(value.bits);}catch{return null;}
  if(raw.length!==SIZE*SIZE/8)return null;
  const cells=new Uint8Array(SIZE*SIZE);
  for(let i=0;i<cells.length;i++)cells[i]=raw.charCodeAt(i>>3)>>(7-i%8)&1?255:0;
  return {cells,pose:value.pose};
}

const TONES={day:{unknown:[.47,.52,.56,.9],seen:[1,1,1,.35],stripe:.07,line:'#1769d2'},night:{unknown:[.012,.02,.03,.93],seen:[.3,.35,.4,.6],stripe:.05,line:'#4d9bff'}};
const LEVELS=['','#f2c200','#ff7a00','#e8231c'];
/** All bands in one mesh, each corner with its own color. Nothing is drawn while the sensors are off, or for a zone without a level. */
function createBands(T,wider=0){
  const quads=6*3*PARTS,corners=new T.BufferGeometry();let told='';
  corners.setAttribute('position',new T.BufferAttribute(new Float32Array(quads*18),3));corners.setAttribute('color',new T.BufferAttribute(new Float32Array(quads*24),4));
  const bands=new T.Mesh(corners,new T.MeshBasicMaterial({vertexColors:true,side:T.DoubleSide,transparent:true,depthWrite:false,depthTest:false}));
  bands.frustumCulled=false;bands.userData.owned=true;bands.visible=false;
  return {bands,paint(zones,night,ego){
    bands.visible=Array.isArray(zones);if(!bands.visible)return;
    const now=`${zones}|${night}|${ego}`;if(now===told)return;told=now;
    const p=corners.attributes.position,c=corners.attributes.color,tone=new T.Color();let n=0;
    zones.forEach((level,zone)=>{if(level===null)return;for(let band=0;band<3;band++){
      const lit=level>0&&band>=3-level,strip=sensorBand(zone,band,ego,wider);
      tone.set(lit?LEVELS[level]:night?'#aab6c2':'#4a5661');
      for(let i=0;i<PARTS;i++)for(const [x,y] of [strip[i][0],strip[i][1],strip[i+1][1],strip[i+1][1],strip[i+1][0],strip[i][0]]){p.setXYZ(n,x,y,.04);c.setXYZW(n++,tone.r,tone.g,tone.b,lit?.95:.16);}
    }});
    corners.setDrawRange(0,n);p.needsUpdate=c.needsUpdate=true;
  }};
}
const AHEAD=2.4,WIDER=.4; // m that the zones in front are drawn further ahead while going forward, our own roof would hide them, and wider
/** The same while the car goes forward, and a line on the side where a vehicle is very close. On top of the vehicles, the one ahead stands right there. */
export function createNearGround(T){
  const group=new T.Group(),{bands,paint}=createBands(T,WIDER);bands.position.x=AHEAD;bands.renderOrder=6;group.add(bands);
  const lines=[-1,1].map(side=>{
    const g=new T.BufferGeometry(),strip=sideLine(side),p=[];
    for(let i=0;i<12;i++)for(const [x,y] of [strip[i][0],strip[i][1],strip[i+1][1],strip[i+1][1],strip[i+1][0],strip[i][0]])p.push(x,y,.04);
    g.setAttribute('position',new T.BufferAttribute(new Float32Array(p),3));
    const m=new T.Mesh(g,new T.MeshBasicMaterial({color:'#ff9620',side:T.DoubleSide,transparent:true,depthWrite:false,depthTest:false}));m.renderOrder=6;m.frustumCulled=false;m.userData.owned=true;m.visible=false;group.add(m);return m;
  });
  group.visible=false;
  return {group,update(near,{night=false,ego=1,side=0,along=0}={}){
    group.visible=!!near;if(!near)return;
    group.position.set(along,side,0);paint(near.level>0?near.zones:null,night,ego);bands.material.opacity=near.level;
    lines.forEach((mesh,i)=>{mesh.visible=near.sides[i]>0;mesh.material.opacity=near.sides[i];mesh.scale.set(ego,ego,1);});
  },dispose(){for(const m of [...lines,bands]){m.geometry.dispose();m.material.dispose();}group.clear();}};
}
export function createReverseGround(T){
  const group=new T.Group(),data=new Uint8Array(SIZE*SIZE),texture=new T.DataTexture(data,SIZE,SIZE,T.RedFormat);let bits=null;
  texture.magFilter=texture.minFilter=T.LinearFilter;texture.unpackAlignment=1;
  const paint=new T.ShaderMaterial({transparent:true,depthWrite:false,side:T.DoubleSide,
    uniforms:{map:{value:texture},pose:{value:new T.Vector3()},camera:{value:0},known:{value:0},level:{value:0},stripe:{value:0},unknown:{value:new T.Vector4()},seen:{value:new T.Vector4()}},
    vertexShader:'varying vec2 at;void main(){at=position.xy;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
    fragmentShader:`uniform sampler2D map;uniform vec3 pose;uniform vec4 unknown,seen;uniform float camera,known,level,stripe;varying vec2 at;
      void main(){
        vec2 car=vec2(at.x-camera,at.y);float c=cos(pose.z),s=sin(pose.z);
        vec2 ground=pose.xy+vec2(c*car.x-s*car.y,s*car.x+c*car.y),uv=ground.yx/${(SIZE*STEP).toFixed(1)}+.5;
        float inside=step(0.,uv.x)*step(uv.x,1.)*step(0.,uv.y)*step(uv.y,1.);
        float was=known*inside*smoothstep(.1,.95,texture2D(map,uv).r);
        float line=stripe*step(.82,fract(ground.x+ground.y));
        vec4 color=mix(vec4(unknown.rgb+line,unknown.a),seen,was);
        gl_FragColor=vec4(color.rgb,color.a*level*(1.-smoothstep(30.,70.,length(at))));
      }`});
  const floor=new T.Mesh(new T.PlaneGeometry(144,144),paint);floor.position.z=.004;floor.renderOrder=-1;floor.frustumCulled=false;floor.userData.owned=true;group.add(floor);
  const lines=[0,1].map(()=>{
    const g=new T.BufferGeometry();g.setAttribute('position',new T.BufferAttribute(new Float32Array(20*18),3).setUsage(T.DynamicDrawUsage));
    const m=new T.Mesh(g,new T.MeshBasicMaterial({side:T.DoubleSide,transparent:true,depthWrite:false}));m.renderOrder=.8;m.frustumCulled=false;m.userData.owned=true;group.add(m);return m;
  });
  const {bands,paint:paintBands}=createBands(T);bands.renderOrder=6;group.add(bands); // a vehicle beside us does not cover them
  group.visible=false;
  return {group,update(shown,{night=false,ego=1}={}){
    group.visible=shown?.level>0;if(!group.visible)return;
    const tone=TONES[night?'night':'day'],u=paint.uniforms,seen=shown.seen;
    u.level.value=shown.level;u.stripe.value=tone.stripe;u.unknown.value.set(...tone.unknown);u.seen.value.set(...tone.seen);u.known.value=seen?1:0;
    u.camera.value=spaceCorners([[0,0],[0,0],[0,0],[0,0]],ego)[0][0];
    if(seen){u.pose.value.set(...seen.pose);if(bits!==seen.cells){bits=seen.cells;data.set(bits);texture.needsUpdate=true;}}
    paintBands(shown.zones,night,ego);bands.material.opacity=shown.level;
    lines.forEach((mesh,i)=>{
      const way=shown.way?.[i];mesh.visible=way?.length===21;if(!mesh.visible)return;
      const p=mesh.geometry.attributes.position;
      for(let k=0;k<20;k++){
        const [a,b]=[way[k],way[k+1]],n=Math.hypot(b[0]-a[0],b[1]-a[1])||1,x=-(b[1]-a[1])/n*.05,y=(b[0]-a[0])/n*.05;
        [[a,1],[a,-1],[b,1],[b,1],[a,-1],[b,-1]].forEach(([q,s],j)=>p.setXYZ(k*6+j,q[0]+s*x,q[1]+s*y,.035));
      }
      p.needsUpdate=true;mesh.material.color.set(tone.line);mesh.material.opacity=shown.level;
    });
  },dispose(){floor.geometry.dispose();paint.dispose();texture.dispose();for(const m of [...lines,bands]){m.geometry.dispose();m.material.dispose();}group.clear();}};
}
