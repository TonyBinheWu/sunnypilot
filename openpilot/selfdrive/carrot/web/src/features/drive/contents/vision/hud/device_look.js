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

// ---- the lines on the road, as reality_scene.py draws them
export const LANE={width:.12,edge:.09,double:.30,dash:5.2,gap:4.2,weak:25,far:110}; // m: widths, distance of a double line, dashes, how far a line that is being crossed is shown
const NEUTRAL=['#868d94','#f5f2d8'],WHITE=['#868d94','#f4f5f2'],YELLOW='#ffcd42',BLUE='#5ab6ff',RED='#e65052',PAINT=.16;
const ANCHORS=[6,14,25];
const precise=(model,i)=>{const s=model?.laneLineStds?.[i];return s>0&&s<=.4;};
const changing=model=>['laneChangeStarting','laneChangeFinishing'].includes(model?.meta?.laneChangeState);

/** Follows a stripe that we cross with the geometry of the current picture (LaneChangeMarkings). Returns the lines that are too weak alone. */
export function createLaneMarkings(){
  let eof=0,tracks=[],continued=new Set();
  return model=>{
    const stamp=Number(model?.timestampEof)||0;if(stamp&&stamp===eof)return continued;
    const previous=changing(model)&&stamp-eof>0&&stamp-eof<=250e6?tracks:[],now=[],weak=new Set(),candidates=[];
    if(stamp)(model.laneLines||[]).slice(0,4).forEach((line,i)=>{
      const p=model.laneLineProbs?.[i],n=line?.x?.length||0;
      if(!(p>=0&&p<=1)||p<=.5&&!(previous.length&&precise(model,i)))return;
      if(n<2||line.y?.length!==n||line.x.some((x,k)=>!finite(x)||!finite(line.y[k])||k&&x<=line.x[k-1])||line.x[0]>ANCHORS[0]||line.x[n-1]<ANCHORS[2])return;
      const row=line.x.map((x,k)=>[x,line.y[k]]),anchor=ANCHORS.map(x=>at(row,x));
      if(p>.5)now.push([anchor,stamp]);else candidates.push([i,anchor]);
    });
    const apart=(a,b)=>Math.max(...a.map((v,k)=>Math.abs(v-b[k])));
    const free=new Set(previous.map((_,k)=>k).filter(k=>stamp-previous[k][1]<=4e9&&!now.some(([anchor])=>apart(anchor,previous[k][0])<=.8)));
    const matches=candidates.flatMap(([i,anchor])=>[...free].map(k=>[apart(anchor,previous[k][0]),i,k,anchor])).sort((a,b)=>a[0]-b[0]);
    for(const [error,i,k,anchor] of matches)if(error+model.laneLineStds[i]<=.8&&free.has(k)&&!weak.has(i)){now.push([anchor,previous[k][1]]);free.delete(k);weak.add(i);}
    eof=stamp;tracks=now;continued=weak;return continued;
  };
}
/** codes: the paint the car reports for the four lines. compact: a C4, only it draws these types and dims what it knows nothing about. */
export function deviceLanes(model,{night=false,codes=[],compact=true,continued=new Set()}={}){
  const i=night?NIGHT:DAY,out=[],H=.03;
  const add=(row,color,alpha,width,offset=0)=>{if(row.length>1)out.push({color,rows:row.map(([x,y])=>[x,y+offset-width/2,H,y+offset+width/2,H,alpha,alpha])});};
  const points=(line,far)=>{
    const row=[];
    for(let k=0;k<Math.min(line?.x?.length||0,line?.y?.length||0,256);k++){
      const x=line.x[k],y=line.y[k];if(!finite(x)||!finite(y)||x>far||Math.abs(y)>30||row.length&&x<=row.at(-1)[0])break;
      if(x>=0)row.push([x,y]);
    }
    return row;
  };
  // The view of the cockpit reaches further back than the one of the device: the line goes on behind the car as it is beside it
  const back=row=>{if(row[0]?.[0]<5)row.unshift([BACK,row[0][1]]);return row;};
  const edges=(model?.roadEdges||[]).slice(0,2),sure=edges.map((_,k)=>model.roadEdgeStds?.[k]>=0&&model.roadEdgeStds[k]<.5);
  edges.forEach((edge,k)=>{
    if(sure[k])add(back(points(edge,LANE.far)),NEUTRAL[i],85/255,LANE.edge);
  });
  (model?.laneLines||[]).slice(0,4).forEach((line,k)=>{
    const prob=model.laneLineProbs?.[k]??0,weak=continued.has(k);if(!(prob>.5)&&!weak)return;
    const row=points(line,weak?LANE.weak:LANE.far),alpha=weak?100/255:Math.min(prob,1);if(!row.length)return;
    let code=codes[k];
    // The model may still call the crossed stripe the left one after it is on our right. The type belongs to the side it is on.
    if(weak&&(k===1&&row[0][1]>=0||k===2&&row[0][1]<=0))code=null;
    if(!weak)back(row);
    const family=Math.floor(code/10),type=code%10;
    if(!compact||!Number.isInteger(code)||family<1||family>3||![0,1,4,5].includes(type)){add(row,NEUTRAL[i],compact?Math.min(alpha,125/255):alpha,LANE.width);return;}
    const color=family===2?YELLOW:family===3?BLUE:WHITE[i];
    if(type>=4)add(row,color,alpha/2,LANE.width,k===1?-LANE.double:LANE.double); // only the inner pattern of a double line is known
    if(type===1||type===4){add(row,color,alpha,LANE.width);return;}
    const cycle=LANE.dash+LANE.gap,start=row[0][0],end=row.at(-1)[0];
    for(let c=Math.floor(start/cycle)*cycle;c<end;c+=cycle){
      const a=Math.max(c,start),b=Math.min(c+LANE.dash,end);if(b>a)add([[a,at(row,a)],...row.filter(([x])=>x>a&&x<b),[b,at(row,b)]],color,alpha,LANE.width);
    }
  });
  return out;
}

/** The painted lines that the camera really saw, along the lane lines and road edges of the current picture. typed: lines whose type is drawn already. */
export function devicePaint(model,paint,{night=false,codes=[],compact=true}={}){
  const i=night?NIGHT:DAY,colors=[WHITE[i],YELLOW,RED],out=[];
  for(const [guide,color,from,to,aside] of paint||[]){
    const edge=guide>=4,line=edge?model?.roadEdges?.[guide-4]:model?.laneLines?.[guide];
    if(!line||!(edge?model.roadEdgeStds?.[guide-4]>=0&&model.roadEdgeStds[guide-4]<.5:model.laneLineProbs?.[guide]>.5))continue;
    const code=codes[guide];if(!edge&&compact&&Number.isInteger(code)&&code>=10&&code<40&&[0,1,4,5].includes(code%10))continue;
    const way=measured(line,LANE.far),a=Math.max(from,BACK),b=Math.min(to,way.at(-1)?.[0]??-Infinity);if(!(b-a>.2))continue;
    const row=[[a,at(way,a)],...way.filter(([x])=>x>a&&x<b),[b,at(way,b)]].filter(p=>finite(p[1]));
    if(row.length>1)out.push({color:colors[color],rows:row.map(([x,y])=>[x,y+aside-PAINT/2,.035,y+aside+PAINT/2,.035,1,1])});
  }
  return out;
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
  const group=new T.Group(),ground=strips(T,1),lanes=strips(T,5),light=strips(T,6),markings=createLaneMarkings(),skies=new Map(),trust=[0,0];
  group.add(ground.mesh,lanes.mesh,light.mesh);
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
    lanes.fill(options.lanes===false?[]:[...deviceLanes(model,{...options,continued:markings(model)}),...devicePaint(model,options.paint,options)]);
  },dispose(){for(const s of [ground,lanes,light]){s.mesh.geometry.dispose();s.mesh.material.dispose();}for(const t of skies.values())t.dispose();skies.clear();group.clear();}};
}
