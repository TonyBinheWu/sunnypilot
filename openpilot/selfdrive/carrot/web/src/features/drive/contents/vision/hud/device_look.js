// Ground, curbs and the path beam as on the C3X and C4 (ui/onroad/scene_ground.py). Display only.
const DAY=0,NIGHT=1;
const SKY=[['#e4e8eb','#cdd2d6'],['#07080a','#191b1f']]; // top and bottom
const ROAD=['#f1f3f5','#101114'],GROUND=['#b9bfc4','#9a9ea3'],CURB=['#9aa1a7','#dadde0'],BEAM={on:'#4c97ff',off:['#5f7f9f','#f2f5f8']};
const SIDE=5.5,STEP=.15,FAR=62,ROAD_FAR=108,BACK=-12; // m: ground beside the road, height of the curb, where they have faded out, behind the car
const SURE=.35,UNSURE=1.1; // m of deviation of a road edge: drawn completely, not at all
const HALF=.83,SOFT=1.45,MOST=1500; // half the path in m, its soft edge, quads
const finite=Number.isFinite,clamp=(n,a,b)=>Math.max(a,Math.min(b,n));

/** Colours of the things scene_3d draws itself. White paint is grey by day, the road is nearly white. */
export const deviceColors=night=>{const i=night?NIGHT:DAY;return {sky:SKY[i][1],road:ROAD[i],verge:GROUND[i],edge:CURB[i],lane:night?'#e6e8ea':'#868d94',path:night?BEAM.off[1]:BEAM.off[0],near:BEAM.on,chevron:BEAM.on};};
const rgb=hex=>[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)/255);

/** The measured part of a line: [forward, right], continued straight behind the car. */
export function measured(line,far){
  const out=[];
  for(let i=0;i<Math.min(line?.x?.length||0,line?.y?.length||0,256);i++){
    const x=line.x[i],y=line.y[i];
    if(!finite(x)||!finite(y)||Math.abs(y)>30||out.length&&x<=out.at(-1)[0])break;
    if(x<0)continue;
    if(x>far){const a=out.at(-1);if(a)out.push([far,a[1]+(y-a[1])*(far-a[0])/(x-a[0])]);break;}
    out.push([x,y]);
  }
  if(out.length<2||out.at(-1)[0]<4)return [];
  if(out[0][0]<=4)out.unshift([BACK,out[0][1]]);
  return out;
}
const at=(line,x)=>{for(let i=1;i<line.length;i++)if(line[i][0]>=x&&line[i-1][0]<=x)return line[i-1][1]+(line[i][1]-line[i-1][1])*(x-line[i-1][0])/(line[i][0]-line[i-1][0]);return NaN;};
export const edgeTrust=std=>finite(std)&&std>=0?clamp((UNSURE-std)/(UNSURE-SURE),0,1):0;

/** Quads as rows of [x, y left, height left, y right, height right, opacity left, opacity right]. */
export function deviceStrips(model,path,{night=false,steering=false,beam=true,solid=1,trust=[0,0]}={}){
  const i=night?NIGHT:DAY,ground=[],light=[],edges=(model?.roadEdges||[]).slice(0,2).map(e=>measured(e,ROAD_FAR));
  if(edges.length===2&&edges.every(e=>e.length)&&trust.every(t=>t>.5)){
    const rows=[];
    for(const [x,left] of edges[0]){const right=at(edges[1],x);if(finite(right)&&right>left)rows.push([x,left,0,right,0,...Array(2).fill(clamp((ROAD_FAR-x)/(ROAD_FAR*.4),0,1))]);}
    ground.push({color:ROAD[i],rows});
  }
  edges.forEach((edge,k)=>{
    if(!edge.length||!(trust[k]>.04))return;
    const side=k?1:-1,near=measured(model.roadEdges[k],FAR),fade=x=>trust[k]*clamp((FAR-x)/(FAR*.62),0,1);
    ground.push({color:GROUND[i],rows:near.map(([x,y])=>[x,y,STEP,y+side*SIDE,STEP,.8*fade(x),0])});
    ground.push({color:CURB[i],rows:near.map(([x,y])=>[x,y,0,y,STEP,.92*fade(x),.92*fade(x)])});
  });
  if(beam){
    const line=measured(path,100).filter(p=>p[0]>=0),end=line.at(-1)?.[0]||1,color=steering?BEAM.on:BEAM.off[i];
    const fade=x=>solid*(1-clamp(x/end,0,1)**2.2);
    light.push({color,rows:line.map(([x,y])=>[x,y-HALF,.03,y+HALF,.03,.95*fade(x),.95*fade(x)])},
      {color,rows:line.map(([x,y])=>[x,y-HALF*SOFT,.03,y-HALF,.03,0,.55*fade(x)])},{color,rows:line.map(([x,y])=>[x,y+HALF,.03,y+HALF*SOFT,.03,.55*fade(x),0])});
  }
  return {ground,light};
}

function strips(T,order){
  const g=new T.BufferGeometry();
  g.setAttribute('position',new T.BufferAttribute(new Float32Array(MOST*18),3).setUsage(T.DynamicDrawUsage));
  g.setAttribute('tint',new T.BufferAttribute(new Float32Array(MOST*24),4).setUsage(T.DynamicDrawUsage));
  const mesh=new T.Mesh(g,new T.ShaderMaterial({transparent:true,depthWrite:false,side:T.DoubleSide,
    vertexShader:'attribute vec4 tint;varying vec4 c;void main(){c=tint;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
    fragmentShader:'varying vec4 c;void main(){gl_FragColor=c;}'}));
  mesh.userData.owned=true;mesh.frustumCulled=false;mesh.renderOrder=order;
  return {mesh,fill(list){
    const p=g.attributes.position,c=g.attributes.tint;let n=0;
    for(const {color,rows} of list){
      const base=rgb(color);
      for(let i=1;i<rows.length&&n<MOST*6;i++){
        const a=rows[i-1],b=rows[i];
        for(const [r,right] of [[a,0],[a,1],[b,1],[a,0],[b,1],[b,0]]){
          p.array.set([r[0],r[right?3:1],r[right?4:2]],n*3);c.array.set([...base,r[right?6:5]],n*4);n++;
        }
      }
    }
    g.setDrawRange(0,n);p.needsUpdate=c.needsUpdate=true;mesh.visible=n>0;return n;
  }};
}

export function createDeviceLook(T){
  const group=new T.Group(),ground=strips(T,1),light=strips(T,6),skies=new Map(),trust=[0,0];
  group.add(ground.mesh,light.mesh);
  function sky(night){
    if(skies.has(night))return skies.get(night);
    const [top,bottom]=SKY[night?NIGHT:DAY].map(rgb),rows=64,data=new Uint8Array(rows*4);
    for(let i=0;i<rows;i++)data.set([0,1,2].map(k=>Math.round(255*(bottom[k]+(top[k]-bottom[k])*i/(rows-1)))).concat(255),i*4);
    const texture=new T.DataTexture(data,1,rows);texture.colorSpace=T.SRGBColorSpace;texture.magFilter=texture.minFilter=T.LinearFilter;texture.needsUpdate=true;
    skies.set(night,texture);return texture;
  }
  return {group,sky,tones:night=>SKY[night?NIGHT:DAY].map(rgb),update(model,path,options){
    // Eased, so that a doubtful edge neither flashes nor vanishes at once
    for(const k of [0,1]){const goal=model?.roadEdgeStds?.length===2?edgeTrust(model.roadEdgeStds[k]):0;trust[k]+=(goal-trust[k])*(goal>trust[k]?.25:.12);}
    const drawn=deviceStrips(model,path,{...options,trust});
    ground.fill(drawn.ground);light.fill(drawn.light);
  },dispose(){for(const s of [ground,light]){s.mesh.geometry.dispose();s.mesh.material.dispose();}for(const t of skies.values())t.dispose();skies.clear();group.clear();}};
}
