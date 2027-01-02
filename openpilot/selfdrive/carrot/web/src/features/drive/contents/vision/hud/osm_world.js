// Real surroundings for the dynamic 3D scene: OpenStreetMap roads, buildings, water and green areas.
// Road surfaces, the lane alignment and the motion between fixes follow the map page of
// andy741217/carrotpilot angle-servo. Display only. Building heights are illustrative, the map has none.
import * as T from 'three';
import {VectorTile} from '@mapbox/vector-tile';
import Pbf from 'pbf';

const ZOOM=14,TILES=1<<ZOOM,RAD=Math.PI/180,DEGREE=111319.49,CIRCUMFERENCE=40075016.686;
export const WORLD_RADIUS=230;
const REBUILD=60,SPACING=14,OVERLAP=1.5,LANE=3.2,CURB=.38,MAX_AGE=2.5,LOST=900000;
const clamp=(n,a,b)=>Math.max(a,Math.min(b,n));
const turn=a=>Math.atan2(Math.sin(a),Math.cos(a));

// [lanes both ways, lanes one way, metres beside the lanes, drawing order]
const ROADS={
  motorway:[4,3,1.8,9],trunk:[4,2,1.8,8],primary:[4,2,1.8,7],secondary:[3,2,1.8,6],tertiary:[2,1,1.8,5],
  unclassified:[1.6,1,.4,4],residential:[1.8,1,.4,4],living_street:[1.4,1,.4,3],busway:[2,1,.4,5],service:[1,1,.2,2],track:[.9,.9,0,1],pedestrian:[1.3,1.3,0,1],
};
const GREEN=new Set(['forest','wood','park','garden','grass','grassland','meadow','scrub','heath','orchard','vineyard','village_green','recreation_ground','golf_course','cemetery','allotments','playground']);
const FIELD=new Set(['farmland','farmyard','greenhouse_horticulture','plant_nursery','greenfield']);

export function roadHalfWidth({kind,link,oneway,oneway_reverse}){
  const row=ROADS[kind];
  if(!row)return 0;
  return (link?1:oneway||oneway_reverse?row[1]:row[0])*LANE/2+(link ? .8 : row[2]);
}
export function tilePosition(lat,lon){
  return [(lon+180)/360*TILES,(1-Math.asinh(Math.tan(lat*RAD))/Math.PI)/2*TILES];
}

function bounds(ring){
  let a=Infinity,b=Infinity,c=-Infinity,d=-Infinity;
  for(let i=0;i<ring.length;i+=2){a=Math.min(a,ring[i]);b=Math.min(b,ring[i+1]);c=Math.max(c,ring[i]);d=Math.max(d,ring[i+1]);}
  return [a,b,c,d];
}
function area(ring){
  let sum=0;
  for(let i=0,j=ring.length-2;i<ring.length;j=i,i+=2)sum+=(ring[j]-ring[i])*(ring[i+1]+ring[j+1]);
  return sum/2;
}
/** One tile, in world tile units. Street names only on request, addresses and points of interest never. */
export function decodeTile(bytes,tileX,tileY,{names=false}={}){
  const tile=new VectorTile(new Pbf(bytes)),roads=[],areas=[],buildings=[],labels=[],streets=[];
  const each=(name,use)=>{
    const layer=tile.layers[name];
    for(let i=0;i<(layer?.length||0);i++){
      const feature=layer.feature(i),read=()=>feature.loadGeometry().map(points=>{
        const ring=new Float64Array(points.length*2);
        points.forEach((p,k)=>{ring[2*k]=tileX+p.x/layer.extent;ring[2*k+1]=tileY+p.y/layer.extent;});
        return ring;
      });
      use(feature.properties,read);
    }
  };
  const polygons=(rings,use)=>{
    // The first ring of a polygon is its outline. Rings turning the other way are its holes.
    let current=null,outside=0;
    for(let ring of rings){
      if(ring.length>=8)ring=ring.subarray(0,ring.length-2); // drop the closing point
      const size=area(ring);
      if(ring.length<6||!size)continue;
      outside||=Math.sign(size);
      if(Math.sign(size)===outside){current={rings:[ring],box:bounds(ring),size:Math.abs(size)};use(current);}
      else current?.rings.push(ring);
    }
  };
  for(const name of ['land','ocean','water_polygons','street_polygons'])each(name,(p,read)=>{
    const kind=name==='land'?(GREEN.has(p.kind)?'green':FIELD.has(p.kind)?'field':''):name==='street_polygons'?(p.tunnel?'':'plaza'):'water';
    if(kind)polygons(read(),polygon=>areas.push(Object.assign(polygon,{kind})));
  });
  each('buildings',(_,read)=>polygons(read(),polygon=>buildings.push(polygon)));
  each('water_lines',(p,read)=>{
    if(!p.tunnel)for(const line of read())areas.push({kind:'stream',line,box:bounds(line),half:p.kind==='river'||p.kind==='canal'?5:1.4});
  });
  each('streets',(p,read)=>{
    if(p.tunnel)return;
    const rail=p.rail===true||p.kind==='rail'||p.kind==='light_rail'||p.kind==='tram',half=rail?1.5:roadHalfWidth(p);
    if(!half||p.kind==='subway')return;
    for(const line of read())if(line.length>=4)roads.push({line,box:bounds(line),half,rail,way:p.oneway?1:p.oneway_reverse?-1:0,order:(rail?0:ROADS[p.kind][3])+(p.bridge?20:0)});
  });
  if(names)each('street_labels',(p,read)=>{
    const rank=ROADS[p.kind]?.[3]||0;
    if(typeof p.name!=='string'||!p.name)return;
    for(const line of read())if(line.length>=4){
      const m=(line.length>>2)*2,name=p.name.slice(0,40);streets.push({name,line});
      if(rank>=4)labels.push({name,x:line[m],y:line[m+1],rank});
    }
  });
  roads.sort((a,b)=>a.order-b.order);
  return {roads,areas,buildings,labels,streets};
}

/** The named street that runs our way right here. streets: [{name, points: [north, east] metres}], here: [north, east, heading]. */
export function streetHere(streets,here,reach=14){
  let best='',least=reach;
  if(here)for(const {name,points} of streets||[])for(let i=1;i<points.length;i++){
    const [n,e]=points[i-1],dn=points[i][0]-n,de=points[i][1]-e,size=dn*dn+de*de;if(size<1)continue;
    const t=clamp(((here[0]-n)*dn+(here[1]-e)*de)/size,0,1),gap=Math.hypot(n+dn*t-here[0],e+de*t-here[1]);
    if(gap<least&&Math.abs(Math.sin(Math.atan2(de,dn)-here[2]))<.5){best=name;least=gap;}
  }
  return best;
}

/** Centre line with mitred edges. Points are [north, east] metres. */
export function roadStrip(points,half){
  const line=points.filter((p,i)=>!i||Math.hypot(p[0]-points[i-1][0],p[1]-points[i-1][1])>.05);
  if(line.length<2)return null;
  const extend=(a,b)=>{const d=Math.hypot(a[0]-b[0],a[1]-b[1]);return [a[0]+(a[0]-b[0])/d*OVERLAP,a[1]+(a[1]-b[1])/d*OVERLAP];};
  const ends=[extend(line[0],line[1]),...line.slice(1,-1),extend(line.at(-1),line.at(-2))],centre=[ends[0]];
  for(let i=1;i<ends.length;i++){
    const a=ends[i-1],b=ends[i],steps=Math.max(1,Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1])/SPACING));
    for(let k=1;k<=steps;k++)centre.push([a[0]+(b[0]-a[0])*k/steps,a[1]+(b[1]-a[1])*k/steps]);
  }
  const normals=[];
  for(let i=1;i<centre.length;i++){
    const n=centre[i][0]-centre[i-1][0],e=centre[i][1]-centre[i-1][1],d=Math.hypot(n,e)||1;
    normals.push([-e/d,n/d]);
  }
  const side=centre.map((_,i)=>{
    const a=normals[Math.max(0,i-1)],b=normals[Math.min(normals.length-1,i)],n=a[0]+b[0],e=a[1]+b[1],d=Math.hypot(n,e);
    if(d<1e-3)return b;
    const scale=1/Math.max(.6,(n*b[0]+e*b[1])/d)/d;
    return [n*scale,e*scale];
  });
  return {centre,side,half};
}

function storeys(box,size){
  // Same building, same height, whatever way it is approached.
  const seed=Math.abs(Math.sin(box[0]*127.1+box[1]*311.7)*43758.5453)%1;
  return size<45?1:size<400?2+Math.floor(seed*3):size<2500?2+Math.floor(seed*4):2+Math.floor(seed*2);
}

const MAIN_ROAD=6,LOW=2,BESIDE=45; // secondary and above; m, the height of a building that near to the route
/** Whether a building stands so near to the route that it could hide it. */
export function besideRoute(points,along,reach=BESIDE){
  if(!along?.length||!points.length)return false;
  let a=Infinity,b=Infinity,c=-Infinity,d=-Infinity;
  for(const [n,e] of points){a=Math.min(a,n);b=Math.min(b,e);c=Math.max(c,n);d=Math.max(d,e);}
  for(let i=1;i<along.length;i++){
    const [n,e]=along[i-1],dn=along[i][0]-n,de=along[i][1]-e;
    if(Math.max(n,n+dn)<a-reach||Math.min(n,n+dn)>c+reach||Math.max(e,e+de)<b-reach||Math.min(e,e+de)>d+reach)continue;
    const size=dn*dn+de*de||1;
    for(const p of points){const t=clamp(((p[0]-n)*dn+(p[1]-e)*de)/size,0,1);if(Math.hypot(n+dn*t-p[0],e+de*t-p[1])<reach)return true;}
  }
  return false;
}

/** Whether a large outline lies over a street, as underground malls and stations do in the map. It would hide the street. */
function overRoad(ring,roads){
  let a=Infinity,b=Infinity,c=-Infinity,d=-Infinity,found=0;
  for(const [n,e] of ring){a=Math.min(a,n);b=Math.min(b,e);c=Math.max(c,n);d=Math.max(d,e);}
  for(const way of roads)if(!way.rail&&way.order%20>=5)for(const [n,e] of way.centre){
    if(n<a||n>c||e<b||e>d)continue;
    let inside=false;
    for(let i=0,j=ring.length-1;i<ring.length;j=i++){const p=ring[i],q=ring[j];if((p[1]>e)!==(q[1]>e)&&n<(q[0]-p[0])*(e-p[1])/(q[1]-p[1])+p[0])inside=!inside;}
    if(inside&&++found>2)return true;
  }
  return false;
}

/** Everything within the radius as two vertex lists. Coordinates are metres north and east of the centre. */
export function buildWorld(tiles,lat,lon,palette,{radius=WORLD_RADIUS,withBuildings=true,storey=3.1,along=null}={}){
  const [cx,cy]=tilePosition(lat,lon),metres=CIRCUMFERENCE*Math.cos(lat*RAD)/TILES,reach=radius/metres;
  const near=box=>box[0]<=cx+reach&&box[2]>=cx-reach&&box[1]<=cy+reach&&box[3]>=cy-reach;
  const at=(ring,i)=>[(cy-ring[i+1])*metres,(ring[i]-cx)*metres];
  const flat=[],flatColors=[],solid=[],normals=[],solidColors=[],lines=[];
  const put=(p,color)=>{flat.push(p[0],p[1],0);flatColors.push(...color);};
  function strip({centre,side},half,color){
    const edge=(i,s)=>[centre[i][0]+side[i][0]*half*s,centre[i][1]+side[i][1]*half*s];
    for(let i=1;i<centre.length;i++){
      const a=centre[i-1],b=centre[i];
      if(Math.min(Math.hypot(...a),Math.hypot(...b))>radius)continue;
      const l=edge(i-1,1),r=edge(i-1,-1),m=edge(i,1),s=edge(i,-1);
      for(const p of [l,r,s,l,s,m])put(p,color);
    }
  }
  const corners=polygon=>polygon.points??=(()=>{
    const contour=polygon.rings.map(ring=>{const out=[];for(let i=0;i<ring.length;i+=2)out.push(new T.Vector2(ring[i]-polygon.box[0],ring[i+1]-polygon.box[1]).multiplyScalar(1e6));return out;});
    return {triangles:T.ShapeUtils.triangulateShape(contour[0],contour.slice(1)),count:contour.reduce((n,r)=>n+r.length,0)};
  })();
  const flatten=polygon=>polygon.rings.flatMap(ring=>{const out=[];for(let i=0;i<ring.length;i+=2)out.push(at(ring,i));return out;});
  const seen=new Set();
  const once=(kind,box)=>{const key=kind+box.map(n=>n.toFixed(7)).join();return !seen.has(key)&&!!seen.add(key);};
  const {field,green,water,plaza,curb,road,rail,wall,roof}=palette,foot=wall.map(n=>n*.62),main=palette.main||road,mainCurb=palette.mainCurb||curb;
  const shades={field,green,water,plaza};
  for(const kind of ['field','green','plaza','water'])for(const tile of tiles)for(const polygon of tile.areas){
    if(polygon.kind!==kind||!polygon.rings||!near(polygon.box))continue;
    const points=flatten(polygon);
    for(const face of corners(polygon).triangles)for(const i of face)put(points[i],shades[kind]);
  }
  for(const tile of tiles)for(const stream of tile.areas)if(stream.kind==='stream'&&near(stream.box)){
    const points=[];for(let i=0;i<stream.line.length;i+=2)points.push(at(stream.line,i));
    const shape=roadStrip(points,stream.half);if(shape)strip(shape,stream.half,water);
  }
  const roads=[];
  for(const tile of tiles)for(const way of tile.roads){
    if(!near(way.box))continue;
    const points=[];for(let i=0;i<way.line.length;i+=2)points.push(at(way.line,i));
    const shape=roadStrip(points,way.half);
    if(shape)roads.push(Object.assign(shape,way));
  }
  roads.sort((a,b)=>a.order-b.order);
  // Every curb first, then every surface, so that junctions merge into one shape. Bridges go over all of it.
  for(const level of [0,1]){
    const group=roads.filter(way=>(way.order>=20)===Boolean(level));
    for(const way of group)if(!way.rail)strip(way,way.half+CURB,way.order%20>=MAIN_ROAD?mainCurb:curb);
    for(const way of group)strip(way,way.half,way.rail?rail:way.order%20>=MAIN_ROAD?main:road);
  }
  for(const way of roads)if(!way.rail)lines.push({centre:way.centre,half:way.half,way:way.way});
  if(withBuildings)for(const tile of tiles)for(const building of tile.buildings){
    if(!near(building.box)||!once('b',building.box))continue;
    const size=building.size*metres*metres;
    if(size<12)continue;
    const points=flatten(building);
    if(size>1500&&along!==null&&overRoad(points.slice(0,building.rings[0].length/2),roads))continue;
    const height=besideRoute(points,along)?LOW:storeys(building.box,size)*storey;
    for(const face of corners(building).triangles)for(const i of face){
      solid.push(points[i][0],points[i][1],height);normals.push(0,0,1);solidColors.push(...roof);
    }
    let first=0;
    for(const ring of building.rings){
      const count=ring.length/2;
      for(let i=0;i<count;i++){
        const a=points[first+i],b=points[first+(i+1)%count],n=b[0]-a[0],e=b[1]-a[1],d=Math.hypot(n,e);
        if(d<.05)continue;
        for(const [p,z] of [[a,0],[b,0],[b,height],[a,0],[b,height],[a,height]]){
          solid.push(p[0],p[1],z);normals.push(-e/d,n/d,0);solidColors.push(...(z?wall:foot));
        }
      }
      first+=count;
    }
  }
  return {lat,lon,lines,flat:new Float32Array(flat),flatColors:new Float32Array(flatColors),
    solid:new Float32Array(solid),normals:new Float32Array(normals),solidColors:new Float32Array(solidColors)};
}

/** Rightmost and leftmost lane line just ahead, metres to the right. They must lie on the map's road. */
export function outerLanes(model){
  const found=[];
  (model?.laneLines||[]).slice(0,4).forEach((line,index)=>{
    if(!((model.laneLineProbs?.[index]??0)>=.5))return;
    for(let i=1;i<Math.min(line.x?.length||0,line.y?.length||0);i++)if(line.x[i-1]<=8&&line.x[i]>=8){
      const y=line.y[i-1]+(line.y[i]-line.y[i-1])*(8-line.x[i-1])/(line.x[i]-line.x[i-1]||1);
      if(Number.isFinite(y))found.push(y);
      break;
    }
  });
  return found.length>1?[Math.min(...found),Math.max(...found)]:null;
}
const WIDE=4,RIGHT=1.5; // m: half width of a road with painted halves, and how far right of its middle the car is at least
/** Smallest sideways move, metres to the right, that puts the car inside the nearest road running its way.
    way of a line: 1 or -1 where one may only drive along or against it, 0 for both directions, then ours is the right half. */
export function roadShift(lines,north,east,heading,lanes=null,none=0){
  const s=Math.sin(heading),c=Math.cos(heading);
  let best=null;
  for(const {centre,half,way} of lines)for(let i=1;i<centre.length;i++){
    const local=p=>{const n=p[0]-north,e=p[1]-east;return [n*c+e*s,e*c-n*s];};
    const [x0,y0]=local(centre[i-1]),[x1,y1]=local(centre[i]);
    if((x0<=0)===(x1<=0)||Math.abs(x1-x0)<.93*Math.hypot(x1-x0,y1-y0)||way*(x1-x0)<0)continue;
    const y=y0+(y1-y0)*-x0/(x1-x0),room=Math.max(half-1.33,0);
    const most=way===0?half>=WIDE?-Math.min(RIGHT,room):0:room;let low=-room,high=most;
    if(lanes){
      low=Math.max(low,lanes[1]-half);high=Math.min(high,lanes[0]+half);
      if(low>high)low=high=clamp((low+high)/2,-room,most);
    }
    const move=clamp(y,low,high)-y;
    if(Math.abs(move)<12&&(best===null||Math.abs(move)<Math.abs(best)))best=move;
  }
  return best??none;
}
/** The roads that our route takes. lines: of buildWorld, along: the route in the same metres. */
export function routeRoads(lines,along,reach=6){
  if(!(along?.length>1))return [];
  return lines.filter(({centre})=>{const some=centre.filter((_,i)=>i%3===0||i===centre.length-1);return some.filter(p=>besideRoute([p],along,reach)).length>=.6*some.length;});
}
/** Another road than the one the car was on has to be it for a while, else the map jumps between two that run side by side. */
export class SteadyShift{
  constructor(wait=1500,step=3){this.wait=wait;this.step=step;this.held=null;this.since=null;}
  update(wanted,now){
    if(this.held===null||Math.abs(wanted-this.held)<this.step){this.held=wanted;this.since=null;}
    else{this.since??=now;if(now-this.since>=this.wait){this.held=wanted;this.since=null;}}
    return this.held;
  }
}

/** Moves with the car between fixes and eases onto each new one. Metres north and east of the first fix. */
/** The place where the car was parked, or one without a direction, is good enough for a map but not for the view of the road. */
export const surePose=pose=>pose?.remembered===true||pose?.direction===false?null:pose;

export class WorldPose{
  constructor(){this.clear();}
  clear(){this.origin=this.fix=this.view=this.lost=null;this.at=0;this.estimated=false;}
  local(lat,lon){return [(lat-this.origin[0])*DEGREE,(lon-this.origin[1])*DEGREE*Math.cos(this.origin[0]*RAD)];}
  accept(pose,now){
    this.estimated=pose?.estimated===true; // the device goes on by itself while there is no fix
    if(!pose||![pose.lat,pose.lon,pose.heading,pose.speed,pose.age].every(Number.isFinite)){if(!this.keep)this.fix=null;return;}
    if(!this.origin||Math.abs(pose.lat-this.origin[0])>.2||Math.abs(pose.lon-this.origin[1])>.2){this.origin=[pose.lat,pose.lon];this.view=null;}
    const [north,east]=this.local(pose.lat,pose.lon);
    this.fix={north,east,heading:pose.heading,speed:pose.speed,yaw:Number.isFinite(pose.yawRate)?pose.yawRate:0,time:now-pose.age*1000,lat:pose.lat,lon:pose.lon};
  }
  static ahead(p,fix,seconds,turning){
    const heading=p.heading+(turning?fix.yaw*seconds:0),middle=(p.heading+heading)/2,d=fix.speed*seconds;
    return {north:p.north+Math.cos(middle)*d,east:p.east+Math.sin(middle)*d,heading};
  }
  /** coast: speed in m/s and turn rate to the right in rad/s, to go on for a while without a position, as in a tunnel. */
  step(now,coast=null){
    const fix=this.fix,age=fix?(now-fix.time)/1000:Infinity;
    if(!(age>=0&&age<=MAX_AGE)){
      if(!this.view||!coast||!Number.isFinite(coast.speed)||!Number.isFinite(coast.yaw)){this.view=null;return null;}
      this.lost??=now;
      if(now-this.lost>LOST){this.view=null;return null;}
      this.view=WorldPose.ahead(this.view,coast,clamp((now-this.at)/1000,0,.2),true);this.at=now;
      return this.view;
    }
    this.lost=null;
    // The heading is already the one of the moment it was sent, only the position is as old as the fix.
    const want=WorldPose.ahead(fix,fix,age,false),dt=clamp((now-this.at)/1000,0,.2);
    this.at=now;
    if(this.view)this.view=WorldPose.ahead(this.view,fix,dt,true);
    if(!this.view||Math.hypot(this.view.north-want.north,this.view.east-want.east)>15)this.view=want;
    else{
      const k=1-Math.exp(-dt/.5);
      this.view.north+=(want.north-this.view.north)*k;this.view.east+=(want.east-this.view.east)*k;
      this.view.heading+=turn(want.heading-this.view.heading)*(1-Math.exp(-dt/.35));
    }
    return this.view;
  }
}

// Outdoors the scene has a sky and ground instead of the plain studio grey.
export const outdoorColors=night=>night?{sky:'#1a2530',verge:'#26313a',edge:'#5b6a76',road:'#1d2227'}:{sky:'#8a9cab',verge:'#6d7268',edge:'#a3a7a6',road:'#3a3d42'};
export function worldPalette(palette,night){
  const mix=(from,to,k)=>new T.Color(from).lerp(new T.Color(to),k);
  const rgb=color=>color.toArray();
  return {ground:'#'+mix(palette.verge,night?'#000000':'#8b8d84',night ? .12 : .34).getHexString(),
    field:rgb(mix(palette.verge,night?'#3d4a33':'#8d9a6b',.42)),green:rgb(mix(palette.verge,night?'#25502f':'#5f8a55',night ? .5 : .62)),
    water:rgb(mix(palette.verge,night?'#17466a':'#4b8db8',.68)),plaza:rgb(mix(palette.verge,palette.edge,.35)),
    curb:rgb(mix(palette.edge,night?'#000000':'#ffffff',night ? .05 : .22)),road:rgb(new T.Color(palette.road)),rail:rgb(mix(palette.road,'#6b5a4a',.45)),
    wall:rgb(mix(palette.verge,night?'#8fa3b8':'#e8e4da',night ? .22 : .5)),roof:rgb(mix(palette.verge,night?'#a9bccd':'#ffffff',night ? .3 : .6))};
}

/** coast(): our own speed and turn rate, keeps the map going without a position. colors(night): own palette for buildWorld.
    rough: also show the place where the car was parked, see `place`.
    route(): {key, points: [[lat, lon]]}, buildings beside it are drawn low.
    lanes(): the middle of our lane as [{centre, half}] on the built map, or null. */
export function createOsmWorld(target,{radius:reachOf=WORLD_RADIUS,rebuild=REBUILD,haze=[45,205],names=false,coast=null,rough=false,colors:paint=null,storey=3.1,route=null,lanes=null}={}){
  const pose=new WorldPose(),tiles=new Map(),scene=new T.Scene(),world=new T.Group(),map=new T.Group();
  let told='',next=0,misses=0,busy=false,built=null,buildKey='',shift=0,shiftAt=0,reveal=0,revealAt=0,steady=new SteadyShift(),closed=false,generation=0;
  pose.keep=!!coast;
  scene.background=new T.Color();scene.fog=new T.Fog(0,33,108);
  scene.add(new T.HemisphereLight('#ffffff','#8d8f94',1.9));
  const sun=new T.DirectionalLight('#fff6e8',1.5);sun.position.set(-40,-60,90);scene.add(sun);
  world.scale.y=-1;scene.add(world);world.add(map);
  const ground=new T.Mesh(new T.PlaneGeometry(1600,1600),new T.MeshBasicMaterial({depthWrite:false}));ground.renderOrder=-3;scene.add(ground);
  // Flat shapes are painted in order without depth, which cannot flicker however far they are.
  const flat=new T.Mesh(new T.BufferGeometry(),new T.MeshBasicMaterial({vertexColors:true,side:T.DoubleSide,depthWrite:false,depthTest:false}));
  const solid=new T.Mesh(new T.BufferGeometry(),new T.MeshLambertMaterial({vertexColors:true,side:T.DoubleSide}));
  flat.renderOrder=-2;solid.renderOrder=-1;
  for(const mesh of [flat,solid]){mesh.frustumCulled=false;mesh.visible=false;map.add(mesh);}
  function drop(mesh){mesh.geometry.dispose();mesh.geometry=new T.BufferGeometry();mesh.visible=false;}
  function clear(){generation++;pose.clear();built=null;buildKey='';shift=reveal=0;steady=new SteadyShift();drop(flat);drop(solid);}
  async function poll(now){
    if(busy||now<next||closed||!target.fetch)return;
    busy=true;const tag=generation;
    try{
      const response=await target.fetch('/api/navigation/scene',{cache:'no-store'});
      if(!response.ok)throw Error();
      const value=(await response.json()).pose,received=target.performance?.now?.()??Date.now();
      if(tag!==generation||closed)return;
      pose.accept(rough?value:surePose(value),received);misses=0;
      told=value?.remembered===true?'remembered':value?.direction===false?'direction':'';
      next=received+(value?400:1500);
    }catch{next=now+(++misses<4?700:5000);} // one lost answer must not hide the map
    finally{busy=false;}
  }
  function request(x,y,now){
    const key=x+'/'+y,entry=tiles.get(key);
    if(entry&&(entry.data||entry.loading||now<entry.retry))return entry;
    const fresh={loading:true,data:null,retry:0,used:now,failed:entry?.failed===true};
    tiles.set(key,fresh);
    target.fetch('/api/navigation/scene/tiles/'+key+'.pbf').then(async response=>{
      if(!response.ok)throw Error();
      fresh.data=decodeTile(new Uint8Array(await response.arrayBuffer()),x,y,{names});fresh.failed=false;
    }).catch(()=>{fresh.failed=true;fresh.retry=(target.performance?.now?.()??Date.now())+20000;}).finally(()=>{fresh.loading=false;});
    return fresh;
  }
  function attribute(geometry,name,values){geometry.setAttribute(name,new T.BufferAttribute(values,3));}
  function build(now,palette,night,low){
    const {lat,lon}=pose.fix,radius=low?Math.min(180,reachOf):reachOf;
    const [px,py]=tilePosition(lat,lon),reach=(radius+rebuild)/(CIRCUMFERENCE*Math.cos(lat*RAD)/TILES),ready=[],keys=[];
    for(let x=Math.floor(px-reach);x<=Math.floor(px+reach);x++)for(let y=Math.floor(py-reach);y<=Math.floor(py+reach);y++){
      const entry=request(x,y,now);entry.used=now;
      if(entry.data){ready.push(entry.data);keys.push(x+'/'+y);}
    }
    for(const [key,entry] of tiles)if(tiles.size>9&&entry.used<now&&!entry.loading)tiles.delete(key);
    if(!ready.length)return;
    const way=route?.()||null,key=[keys.join(),palette.sky,palette.road,palette.verge,night,low,way?.key||''].join('|');
    if(built&&key===buildKey&&Math.hypot((lat-built.lat)*DEGREE,(lon-built.lon)*DEGREE*Math.cos(lat*RAD))<rebuild)return;
    const along=way&&way.points.map(p=>[(p[0]-lat)*DEGREE,(p[1]-lon)*DEGREE*Math.cos(lat*RAD)]),colors=paint?paint(night):worldPalette(palette,night),data=buildWorld(ready,lat,lon,colors,{radius,storey,along});
    drop(flat);drop(solid);
    attribute(flat.geometry,'position',data.flat);attribute(flat.geometry,'color',data.flatColors);flat.visible=data.flat.length>0;
    attribute(solid.geometry,'position',data.solid);attribute(solid.geometry,'normal',data.normals);attribute(solid.geometry,'color',data.solidColors);solid.visible=data.solid.length>0;
    ground.material.color.set(colors.ground);
    const labels=[],metres=CIRCUMFERENCE*Math.cos(lat*RAD)/TILES;
    if(names)for(const tile of ready)for(const {name,x,y,rank} of tile.labels)labels.push({name,rank,at:[(py-y)*metres,(x-px)*metres]});
    const streets=[];
    if(names)for(const tile of ready)for(const {name,line} of tile.streets||[]){
      const points=[];for(let i=0;i<line.length;i+=2)points.push([(py-line[i+1])*metres,(line[i]-px)*metres]);
      if(points.some(p=>Math.abs(p[0])<radius&&Math.abs(p[1])<radius))streets.push({name,points});
    }
    built={lat,lon,lines:data.lines,ours:routeRoads(data.lines,along),labels,streets,triangles:(data.flat.length+data.solid.length)/9};buildKey=key;
  }
  /** Where the car is now. False: there is nothing trustworthy to draw. */
  function place(now,model){
    const view=pose.step(now,coast?.()??null);
    if(!view||!built){reveal=0;revealAt=now;return false;}
    const [north,east]=pose.local(built.lat,built.lon),n=view.north-north,e=view.east-east,s=Math.sin(view.heading),c=Math.cos(view.heading);
    if(model!==undefined){
      const ours=lanes?.(),exact=ours?.length?roadShift(ours,n,e,view.heading):0,wide=outerLanes(model);
      // The route knows which of two roads side by side is ours
      const wanted=steady.update(exact||(roadShift(built.ours,n,e,view.heading,wide,null)??roadShift(built.lines,n,e,view.heading,wide)),now);
      shift+=(wanted-shift)*(1-Math.exp(-clamp((now-shiftAt)/1000,0,1)/1.2));shiftAt=now;
    }
    map.rotation.z=-view.heading;
    map.position.set(-(n*c+e*s),-(e*c-n*s)+shift,0);
    map.updateMatrix();
    reveal=Math.min(1,reveal+clamp((now-revealAt)/1000,0,.2)/1.2);revealAt=now;
    scene.fog.near=haze[0]*(.73+.27*reveal);scene.fog.far=haze[1]*(.53+.47*reveal);
    return true;
  }
  return {scene,place,map,
    get built(){return built;},
    /** Metres north and east on the map as it is built now. */
    local(lat,lon){return built&&[(lat-built.lat)*DEGREE,(lon-built.lon)*DEGREE*Math.cos(built.lat*RAD)];},
    /** Our place on it. */
    get here(){const v=pose.view;if(!v||!built)return null;const [n,e]=pose.local(built.lat,built.lon);return [v.north-n,v.east-e,v.heading];},
    /** What is not sure about the place: 'remembered', where the car was parked, 'direction', or ''. */
    get rough(){return rough&&pose.view?told:'';},
    get road(){return streetHere(built?.streets,this.here);},
    get coasting(){return (pose.lost!==null||pose.estimated)&&!!pose.view;},
    update(now,{model=null,palette,night=false,low=false}){
      void poll(now);
      if(pose.fix)build(now,palette,night,low);
      scene.background.set(palette.sky);scene.fog.color.set(palette.sky);
      return place(now,model);
    },
    clear,
    get fog(){return scene.fog;},
    get speed(){return pose.fix?.speed||0;},
    /** Why there is no map: 'position', 'tiles' (no map data and no network), 'loading', or ''. */
    get reason(){return !pose.fix&&!pose.view?'position':built?'':[...tiles.values()].some(t=>t.failed)?'tiles':'loading';},
    snapshot:()=>({ready:!!built&&!!pose.view,tiles:[...tiles.values()].filter(t=>t.data).length,triangles:built?.triangles||0,shift:+shift.toFixed(2)}),
    dispose(){closed=true;clear();tiles.clear();flat.material.dispose();solid.material.dispose();ground.geometry.dispose();ground.material.dispose();},
  };
}
