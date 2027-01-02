// The home screen: the real streets around the car, its route and the vehicles it sees. Display only.
import * as T from 'three';
import {createOsmWorld,outdoorColors,roadStrip} from '../drive/contents/vision/hud/osm_world.js';
import {routeAhead,turnArrow} from './route.js';
import {laneLines,laneRoads,laneShapes} from './map_lanes.js';
import {displayX} from '../cockpit/spacing.js';
import {createFader} from '../cockpit/fade_materials.js';

const rgb=color=>new T.Color(color).toArray();
const DAY={sky:'#dfe9ef',ground:'#eaeef0',field:'#dfe7d6',green:'#c9dfc6',water:'#9cc3dc',plaza:'#dfe5e9',curb:'#b9c7d0',road:'#ffffff',main:'#ffe3a0',mainCurb:'#dcb95e',rail:'#c9c2ba',wall:'#eef3f6',roof:'#ffffff'};
const NIGHT={sky:'#0b1622',ground:'#121c26',field:'#17241f',green:'#16302b',water:'#17466a',plaza:'#1a2630',curb:'#1a2732',road:'#3d4d59',main:'#6a6748',mainCurb:'#2f312b',rail:'#2c2a2c',wall:'#2b3b48',roof:'#364858'};
export const mapColors=night=>Object.fromEntries(Object.entries(night?NIGHT:DAY).map(([key,value])=>[key,key==='ground'||key==='sky'?value:rgb(value)]));
const VIEWS=Object.freeze({min:.45,max:2.6,normal:1});
const clamp=(n,a,b)=>Math.max(a,Math.min(b,n));

/** Distance and height of the camera for a zoom, wider at speed so that the next turn is in the picture. */
export function mapCamera(width,height,{zoom=1,speed=0,yaw=0}={}){
  const portrait=height>width,wide=1+.7*clamp((speed-8)/22,0,1),range=(portrait?190:165)*wide/clamp(zoom,VIEWS.min,VIEWS.max);
  const pitch=.86-.10*clamp(1/zoom-1,-1,1);
  return {position:[-range*Math.cos(pitch)*Math.cos(yaw),range*Math.cos(pitch)*Math.sin(yaw),range*Math.sin(pitch)],fov:portrait?52:38,range};
}

const SCALE=1.15,EGO_SCALE=2; // on the map, larger than life
const FAINT=.62; // of the others, so that our own place is found at a glance
const MARK=.056; // half the size of our own mark, part of the height of the picture
const BODY={car:[4.6,1.9,1.45],van:[5.1,2,2],truck:[8.2,2.5,3],bus:[10.5,2.55,3.1],motorcycle:[2.1,.75,1.35],bicycle:[1.8,.6,1.3],person:[.6,.6,1.7]};
export function vehicleBody(kind){return BODY[kind]?kind:'car';}

function mesh(kind){
  const [length,width,height]=BODY[kind],points=[],shade=[];
  const quad=(a,b,c,d,s)=>{for(const p of [a,b,c,a,c,d]){points.push(...p);shade.push(s,s,s);}};
  const box=(x0,x1,w0,z0,z1,w1,front,back,s)=>{
    const l=[[x0,-w0,z0],[x1,-w0,z0],[x1,w0,z0],[x0,w0,z0]],u=[[x0+back,-w1,z1],[x1-front,-w1,z1],[x1-front,w1,z1],[x0+back,w1,z1]];
    for(let i=0;i<4;i++){const j=(i+1)%4;quad(l[i],l[j],u[j],u[i],s*[.72,.9,.72,.8][i]);}
    quad(u[0],u[1],u[2],u[3],s);
  };
  const h=width/2,L=length/2;
  if(kind==='person')box(-.25,.25,.25,0,height,.2,0,0,1);
  else if(kind==='motorcycle'||kind==='bicycle'){box(-L,L,h*.5,.2,height*.6,h*.4,0,0,.8);box(-L*.35,L*.3,h,height*.45,height,h*.7,.1,.1,1);}
  else if(kind==='car'){box(-L,L,h,.22,height*.6,h*.96,0,0,1);box(-L*.82,L*.42,h*.9,height*.6,height,h*.72,.9,.55,.32);}
  else box(-L,L,h,.25,height,h*.97,kind==='van'?.5:.1,0,1);
  const g=new T.BufferGeometry();
  g.setAttribute('position',new T.Float32BufferAttribute(points,3));g.setAttribute('color',new T.Float32BufferAttribute(shade,3));
  return g;
}

/** Our own place: a white disc with a blue arrow and a soft ring, the same size at every zoom and above everything else. */
function ownMark(){
  const group=new T.Group(),layer=(geometry,color,order,opacity=1)=>{
    const m=new T.Mesh(geometry,new T.MeshBasicMaterial({color,side:T.DoubleSide,transparent:true,opacity,depthTest:false,depthWrite:false}));m.renderOrder=order;m.frustumCulled=false;group.add(m);return m;
  };
  const shape=new T.Shape();shape.moveTo(.76,0);shape.lineTo(-.52,.56);shape.lineTo(-.26,0);shape.lineTo(-.52,-.56);shape.closePath();
  layer(new T.CircleGeometry(1.36,48),'#ffffff',20,.34);layer(new T.CircleGeometry(1.05,48),'#0b2a4d',21);layer(new T.CircleGeometry(1,48),'#ffffff',22);layer(new T.ShapeGeometry(shape),'#1463d8',23);
  return {group,dispose(){for(const m of group.children){m.geometry.dispose();m.material.dispose();}}};
}

// Metro, train, plane, school, cross
const PLACE_MARKS={subway:'M6 4h12v12H6zM6 10h12M9 13v.1M15 13v.1M8 16l-3 5M16 16l3 5',train:'M7 3h10l2 6v8H5V9zM5 10h14M9 14v.1M15 14v.1M8 17l-3 4M16 17l3 4',airport:'M12 2v20M12 8L2 14M12 8l10 6M12 18l-4 3M12 18l4 3',school:'M2 9l10-5 10 5-10 5zM6 11v6q6 4 12 0v-6M22 9v7',hospital:'M12 4v16M4 12h16'};
export function createMapHome(doc,target,{coast=null,rendererFactory=options=>new T.WebGLRenderer(options)}={}){
  const canvas=doc.createElement('canvas');canvas.className='cab-map';canvas.setAttribute('aria-label','地圖');
  const tags=doc.createElement('div');tags.className='cab-street-names';tags.setAttribute('aria-hidden','true');
  const posts=doc.createElement('div');posts.className='cab-signals';posts.setAttribute('aria-hidden','true');let lights=[];
  const spots=doc.createElement('div');spots.className='cab-places';spots.setAttribute('aria-hidden','true');let places=[];
  let renderer=null,failed=false;
  const world=createOsmWorld(target,{radius:620,rebuild:140,haze:[430,640],names:true,coast,rough:true,colors:mapColors,storey:1.9,route:()=>({key:routeKey,points:route.map(([lon,lat])=>[lat,lon])}),lanes:()=>ownLane&&laneLines(roads,ownLane)});
  let roads=[],laneRows=[],laneKey='',lanesDrawn='',ownLane=null,laneAt=-Infinity;
  const camera=new T.PerspectiveCamera(38,1,2,1400),traffic=new T.Group();traffic.scale.y=-1;world.scene.add(traffic);const mark=ownMark();world.scene.add(mark.group);
  const geometries=new Map(),nodes=new Map(),pool=[],fader=createFader();
  const material=color=>new T.MeshBasicMaterial({color,vertexColors:true,side:T.DoubleSide});
  const paints={lead:material('#5de0b0'),day:material('#5f7385'),night:material('#a9bac8'),dayStill:material('#8f9ca7'),nightStill:material('#6b7882'),soft:material('#cb99f3')};
  const lamp=new T.MeshBasicMaterial({color:'#ff4038'}),shadow=new T.MeshBasicMaterial({color:'#000',transparent:true,opacity:.22,depthWrite:false});
  const plane=new T.PlaneGeometry(1,1),lampBox=new T.BoxGeometry(.1,.42,.16);
  const lines=[['#0d4fb3',6.2,-.9],['#2f8dff',4.5,-.8]].map(([color,half,order])=>{
    const m=new T.Mesh(new T.BufferGeometry(),new T.MeshBasicMaterial({color,side:T.DoubleSide,depthTest:false,depthWrite:false}));
    m.renderOrder=order;m.frustumCulled=false;m.visible=false;m.userData.half=half;world.map.add(m);return m;
  });
  const arrow=new T.Mesh(new T.BufferGeometry(),new T.MeshBasicMaterial({color:'#fff',side:T.DoubleSide,depthTest:false,depthWrite:false}));
  arrow.renderOrder=-.7;arrow.frustumCulled=false;arrow.visible=false;world.map.add(arrow);let turnIn=null;
  const painted=[-1.9,-.75].map(order=>{const m=new T.Mesh(new T.BufferGeometry(),new T.MeshBasicMaterial({vertexColors:true,side:T.DoubleSide,depthTest:false,depthWrite:false}));m.renderOrder=order;m.frustumCulled=false;m.visible=false;world.map.add(m);return m;});
  let route=[],routeKey='',routeAt=-Infinity,drawn='',zoom=1,yaw=0,turnAt=-Infinity,last=0,labelAt=0,eased=null;

  function node(){
    const found=pool.pop();if(found)return found;
    const group=new T.Group(),body=new T.Mesh(),dark=new T.Mesh(plane,shadow),l=new T.Mesh(lampBox,lamp),r=new T.Mesh(lampBox,lamp);
    dark.position.z=.05;dark.renderOrder=-.5;group.add(dark,body,l,r);group.userData={body,dark,lamps:[l,r]};return group;
  }
  function dress(group,kind,paint,brake){
    const {body,dark,lamps}=group.userData,[length,width]=BODY[kind];
    if(!geometries.has(kind))geometries.set(kind,mesh(kind));
    body.geometry=geometries.get(kind);body.material=paint;dark.scale.set(length*1.12,width*1.25,1);
    lamps.forEach((m,i)=>{m.visible=!['person','motorcycle','bicycle'].includes(kind);m.position.set(-length/2-.02,(i?1:-1)*width*.34,.75);m.scale.setScalar(brake?1.7:1);});
  }
  function vehicles(list,dt,{night,lead}){
    const seen=new Set();
    for(const o of list){
      if(!Number.isFinite(o.x)||!Number.isFinite(o.y)||o.kind==='traffic light')continue;
      const kind=vehicleBody(o.kind),id=String(o.id);seen.add(id);
      let n=nodes.get(id);
      const x=displayX(o.x,kind,{ego:EGO_SCALE,other:SCALE}),heading=Number.isFinite(o.heading)?o.heading:0;
      if(!n){n=node();n.position.set(x,o.y,0);n.rotation.z=heading;nodes.set(id,n);traffic.add(n);}
      fader.restore(n);
      const k=1-Math.exp(-dt/.16);
      if(Math.hypot(n.position.x-x,n.position.y-o.y)>8)n.position.set(x,o.y,0);
      else{n.position.x+=(x-n.position.x)*k;n.position.y+=(o.y-n.position.y)*k;}
      n.rotation.z+=Math.atan2(Math.sin(heading-n.rotation.z),Math.cos(heading-n.rotation.z))*k;
      // The car we follow keeps its color until it is gone
      const led=n.userData.led=id===lead||o.sourceId===lead&&lead!==null||o.lost===true&&n.userData.led===true;
      dress(n,kind,led?paints.lead:['motorcycle','bicycle','person'].includes(kind)?paints.soft:o.still>.5||o.parked?night?paints.nightStill:paints.dayStill:night?paints.night:paints.day,false);
      // Slightly larger than life, a car would be a few pixels from up here
      n.scale.setScalar(SCALE);
      fader.apply(n,(Number.isFinite(o.opacity)?o.opacity:1)*(led?1:FAINT));
    }
    for(const [id,n] of nodes)if(!seen.has(id)){fader.restore(n);n.userData.led=false;traffic.remove(n);nodes.delete(id);if(pool.length<24)pool.push(n);}
  }
  /** Surface and lines of the roads whose lanes the map knows. */
  function paintLanes(night){
    const built=world.built;if(!built)return;
    const key=[laneKey,routeKey,built.lat,built.lon,night].join('|');if(key===lanesDrawn)return;lanesDrawn=key;
    const c=mapColors(night),mark=night?{line:'#8a9aa6',mainLine:'#cfcaa0',centre:'#d9a520'}:{line:'#b4c0c8',mainLine:'#b98f35',centre:'#d08a00'};
    roads=laneRoads(laneRows,world.local);
    const shapes=laneShapes(roads,built.lines,route.map(([lon,lat])=>world.local(lat,lon)),{main:c.main,plain:c.road,taken:[1,1,1],...Object.fromEntries(Object.entries(mark).map(([k,v])=>[k,rgb(v)]))});
    [shapes.ground,shapes.over].forEach(({points,colors},i)=>{
      const m=painted[i];m.geometry.dispose();m.geometry=new T.BufferGeometry();m.visible=points.length>0;
      m.geometry.setAttribute('position',new T.Float32BufferAttribute(points,3));m.geometry.setAttribute('color',new T.Float32BufferAttribute(colors,3));
    });
  }
  function pointTurn(points){
    const shape=points.length>3?roadStrip(points,1.1):null;arrow.visible=!!shape;arrow.geometry.dispose();arrow.geometry=new T.BufferGeometry();
    if(!shape)return;
    const out=[],{centre,side}=shape,edge=(i,w)=>[centre[i][0]+side[i][0]*w,centre[i][1]+side[i][1]*w,0],last=centre.length-1;
    for(let i=1;i<centre.length;i++){const a=edge(i-1,1.1),b=edge(i-1,-1.1),c=edge(i,1.1),d=edge(i,-1.1);for(const p of [a,b,d,a,d,c])out.push(...p);}
    const [n,e]=side[last],size=Math.hypot(n,e)||1;out.push(...edge(last,3.6),...edge(last,-3.6),centre[last][0]+e/size*8,centre[last][1]-n/size*8,0);
    arrow.geometry.setAttribute('position',new T.Float32BufferAttribute(out,3));
  }
  function ribbon(now){
    const built=world.built,here=world.here,key=built?routeKey+'|'+built.lat+'|'+built.lon:'';
    if(!built||!here||(key===drawn&&now-routeAt<1000))return;
    drawn=key;routeAt=now;
    const ahead=routeAhead(route.map(([lon,lat])=>world.local(lat,lon)),here),shape=ahead.length?roadStrip(ahead,1):null;
    for(const line of lines){
      line.visible=!!shape;line.geometry.dispose();line.geometry=new T.BufferGeometry();
      if(!shape)continue;
      const out=[],{centre,side}=shape,h=line.userData.half,edge=(i,s)=>[centre[i][0]+side[i][0]*h*s,centre[i][1]+side[i][1]*h*s,0];
      for(let i=1;i<centre.length;i++){const a=edge(i-1,1),b=edge(i-1,-1),c=edge(i,1),d=edge(i,-1);for(const p of [a,b,d,a,d,c])out.push(...p);}
      line.geometry.setAttribute('position',new T.Float32BufferAttribute(out,3));
    }
    pointTurn(turnArrow(ahead,here,turnIn));
  }
  const spot=new T.Vector3();
  function names(now,width,height,keep){
    if(now-labelAt<120)return;labelAt=now;
    const used=[],seen=new Set(),shown=[];
    for(const label of [...(world.built?.labels||[])].sort((a,b)=>b.rank-a.rank)){
      if(shown.length>=6)break;
      if(seen.has(label.name))continue;
      world.map.localToWorld(spot.set(label.at[0],label.at[1],0)).project(camera);
      if(spot.z>1||spot.z<-1)continue;
      const x=(spot.x+1)/2*width,y=(1-spot.y)/2*height,half=label.name.length*9+14;
      if(x-half<keep.left||x+half>width-keep.right||y<keep.top||y>height-keep.bottom||Math.abs(x-width*keep.x)<half+16&&Math.abs(y-height*keep.y)<70)continue;
      if(used.some(u=>Math.abs(u[0]-x)<u[2]+half&&Math.abs(u[1]-y)<34))continue;
      used.push([x,y,half]);seen.add(label.name);shown.push([label.name,x,y]);
    }
    while(tags.children.length<shown.length)tags.append(doc.createElement('span'));
    [...tags.children].forEach((tag,i)=>{
      const row=shown[i];tag.hidden=!row;if(!row)return;
      if(tag.textContent!==row[0])tag.textContent=row[0];
      tag.style.transform=`translate(-50%,-50%) translate(${row[1].toFixed(0)}px,${row[2].toFixed(0)}px)`;if(tag.dataset){tag.dataset.x=row[1].toFixed(0);tag.dataset.y=row[2].toFixed(0);}
    });
  }
  /** Where traffic lights stand. The map does not know their color. */
  function signals(width,height,keep){
    const shown=[];
    for(const [lat,lon] of world.built?lights:[]){
      if(shown.length>=12)break;
      const at=world.local(lat,lon);world.map.localToWorld(spot.set(at[0],at[1],6)).project(camera);
      if(spot.z>1||spot.z<-1)continue;
      const x=(spot.x+1)/2*width,y=(1-spot.y)/2*height;
      if(x<keep.left+20||x>width-keep.right-20||y<keep.top+10||y>height-keep.bottom-10||shown.some(s=>Math.abs(s[0]-x)<50&&Math.abs(s[1]-y)<26))continue;
      shown.push([x,y,clamp(1.25-spot.z*.4,.6,1)]);
    }
    while(posts.children.length<shown.length){
      const NS='http://www.w3.org/2000/svg',svg=doc.createElementNS(NS,'svg'),add=(tag,values)=>{const n=doc.createElementNS(NS,tag);for(const [k,v] of Object.entries(values))n.setAttribute(k,v);svg.append(n);};
      svg.setAttribute('viewBox','0 0 44 20');add('rect',{x:1,y:1,width:42,height:18,rx:9});for(const cx of [11,22,33])add('circle',{cx,cy:10,r:5});posts.append(svg);
    }
    [...posts.children].forEach((n,i)=>{const s=shown[i];n.style.display=s?'':'none';if(s)n.style.transform=`translate(-50%,-50%) translate(${s[0].toFixed(0)}px,${s[1].toFixed(0)}px)`;});
  }
  /** Stations, schools and so on. They keep away from the names and our own way. */
  function marks(width,height,keep){
    const shown=[],taken=[...tags.children].filter(t=>!t.hidden&&t.dataset?.x).map(t=>[+t.dataset.x,+t.dataset.y,t.textContent.length*9+34]);
    for(const [lat,lon,kind] of world.built?places:[]){
      if(shown.length>=6)break;
      if(!Object.hasOwn(PLACE_MARKS,kind))continue;
      const at=world.local(lat,lon);world.map.localToWorld(spot.set(at[0],at[1],12)).project(camera);
      if(spot.z>1||spot.z<-1)continue;
      const x=(spot.x+1)/2*width,y=(1-spot.y)/2*height;
      if(x<keep.left+24||x>width-keep.right-24||y<keep.top+24||y>height-keep.bottom-24||Math.abs(x-width*keep.x)<46||taken.some(t=>Math.abs(t[0]-x)<t[2]&&Math.abs(t[1]-y)<40)||shown.some(s=>Math.hypot(s[0]-x,s[1]-y)<70))continue;
      shown.push([x,y,kind]);
    }
    while(spots.children.length<shown.length)spots.append(doc.createElement('span'));
    [...spots.children].forEach((n,i)=>{const s=shown[i];n.style.display=s?'':'none';if(!s)return;
      if(n.dataset.kind!==s[2]){n.dataset.kind=s[2];n.innerHTML=`<svg viewBox="0 0 24 24"><path d="${PLACE_MARKS[s[2]]}"/></svg>`;}
      n.style.transform=`translate(-50%,-50%) translate(${s[0].toFixed(0)}px,${s[1].toFixed(0)}px)`;});
  }
  return {canvas,tags,posts,spots,
    /** [[latitude, longitude, kind]] nearest first */
    setPlaces(list){places=Array.isArray(list)?list.filter(p=>Array.isArray(p)&&Number.isFinite(p[0])&&Number.isFinite(p[1])).slice(0,24):[];},
    /** [[latitude, longitude]] nearest first */
    setSignals(list){lights=Array.isArray(list)?list.filter(p=>Array.isArray(p)&&p.every(Number.isFinite)).slice(0,80):[];},
    setRoute(coordinates,id=''){const key=id+':'+coordinates.length;if(key!==routeKey){route=coordinates;routeKey=key;routeAt=-Infinity;}},
    /** Roads with their lanes around us, as the device gives them. */
    setLanes(rows){laneRows=Array.isArray(rows)?rows:[];laneKey=laneRows.length+':'+JSON.stringify(laneRows[0]||'')+JSON.stringify(laneRows.at(-1)||'');},
    /** [our lane from the left, lanes] or null. A moment without it does not move the car on the map. */
    setOwnLane(lane,now){if(Array.isArray(lane)&&lane[0]>=1){ownLane=lane;laneAt=now;}else if(now-laneAt>4000)ownLane=null;},
    /** Metres to the next turn, null without one. */
    setTurn(metres){turnIn=Number.isFinite(metres)?metres:null;},
    zoomBy(factor){zoom=clamp(zoom*factor,VIEWS.min,VIEWS.max);},
    turnBy(angle,now){yaw=Math.atan2(Math.sin(yaw+angle),Math.cos(yaw+angle));turnAt=now;},
    recentre(){zoom=1;yaw=0;turnAt=-Infinity;},
    get moved(){return zoom!==1||yaw!==0;},
    /** place: where the car is on the screen, 0 to 1. keep: pixels covered at the edges. Returns whether there is a map. */
    render(now,{width,height,ratio=1,tracks=[],model=null,night=false,speed=0,lead=null,place={x:.5,y:.66},keep={left:0,right:0,top:0,bottom:0}}){
      if(failed||!(width>0)||!(height>0))return false;
      if(!renderer){
        try{renderer=rendererFactory({canvas,antialias:ratio<2,powerPreference:'low-power'});renderer.outputColorSpace=T.SRGBColorSpace;}
        catch{failed=true;return false;}
      }
      const dt=clamp((now-last)/1000,0,.25);last=now;
      renderer.setPixelRatio(ratio);renderer.setSize(width,height,false);
      if(yaw&&now-turnAt>8000)yaw*=Math.exp(-dt/.4),Math.abs(yaw)<.01&&(yaw=0);
      const colors=night?NIGHT:DAY;
      const ready=world.update(now,{model,palette:{path:'#000',lane:'#fff',...outdoorColors(night),sky:colors.sky},night});
      const want=mapCamera(width,height,{zoom,speed,yaw}),k=1-Math.exp(-dt/.35);
      eased=eased?{position:want.position.map((v,i)=>eased.position[i]+(v-eased.position[i])*k),fov:want.fov}:want;
      camera.fov=eased.fov;camera.aspect=width/height;camera.position.set(...eased.position);camera.up.set(0,0,1);camera.lookAt(0,0,0);
      camera.setViewOffset(width,height,(.5-place.x)*width,(.5-place.y)*height,width,height);camera.updateProjectionMatrix();camera.updateMatrixWorld();
      // Flat on the road it would be squeezed, so it leans towards us
      const size=MARK*2*Math.tan(camera.fov*Math.PI/360)*Math.hypot(...eased.position);mark.group.scale.setScalar(size);mark.group.rotation.set(0,-.35,0);
      mark.group.visible=ready;
      vehicles(tracks,dt,{night,lead});
      traffic.visible=ready;
      if(ready){paintLanes(night);ribbon(now);world.scene.updateMatrixWorld();names(now,width,height,{...keep,...place});signals(width,height,keep);marks(width,height,{...keep,...place});}
      else{for(const n of spots.children)n.style.display='none';for(const tag of tags.children)tag.hidden=true;for(const n of posts.children)n.style.display='none';}
      renderer.render(world.scene,camera);
      return ready;
    },
    get coasting(){return world.coasting;},
    /** Why there is no map: 'drawing' when this screen cannot draw it, else see createOsmWorld. */
    get reason(){return failed?'drawing':world.reason;},
    get rough(){return world.rough;},
    /** Name of the road below us, '' when the map does not tell. */
    get road(){return world.road;},
    snapshot:()=>({own:mark.group.visible,...world.snapshot(),vehicles:nodes.size,route:lines[0].visible,arrow:arrow.visible,lanes:roads.length,names:[...tags.children].filter(t=>!t.hidden).map(t=>t.textContent)}),
    dispose(){
      fader.dispose();mark.dispose();world.dispose();renderer?.dispose();renderer=null;failed=true;
      for(const g of geometries.values())g.dispose();for(const m of [...Object.values(paints),lamp,shadow])m.dispose();plane.dispose();lampBox.dispose();
      for(const line of [...lines,arrow,...painted]){line.geometry.dispose();line.material.dispose();}
    },
  };
}
