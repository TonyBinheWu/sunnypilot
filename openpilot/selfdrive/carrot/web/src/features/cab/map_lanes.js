// The lanes of the roads around, from the map. Only where the map says how many there are. Display only.
import {besideRoute,roadStrip} from '../drive/contents/vision/hud/osm_world.js';

export const LANE=4; // m, a little wider than life so that a car fits
const DASH=5,GAP=7,MARK=.28,CELL=40,ON_ROUTE=9;
const valid=row=>Array.isArray(row)&&row[0]>=2&&row[0]<=7&&Array.isArray(row[3])&&row[3].length>=4&&row[3].every(Number.isFinite);

/** rows: [lanes, one way, main road, [lat, lon, ...]] in the direction of travel. Returns roads with their shape on the built map. */
export function laneRoads(rows,local,reach=700){
  const out=[];
  for(const row of Array.isArray(rows)?rows:[]){
    if(!valid(row))continue;
    const points=[];for(let i=0;i+1<row[3].length;i+=2)points.push(local(row[3][i],row[3][i+1]));
    if(!points.some(p=>Math.abs(p[0])<reach&&Math.abs(p[1])<reach))continue;
    // We drive on the right: of a road for both directions ours is the right half
    const shape=roadStrip(points,1);if(shape)out.push({count:row[0],oneway:row[1]===true,main:row[2]===true,offset:row[1]===true?0:row[0]*LANE/2,centre:shape.centre,side:shape.side});
  }
  return out;
}
const at=(road,i,away)=>[road.centre[i][0]+road.side[i][0]*away,road.centre[i][1]+road.side[i][1]*away];
/** The middle of our lane on every road with that many, to put our car there. own from the left, from 1. */
export function laneLines(roads,lane){
  if(!lane||!(lane[0]>=1&&lane[0]<=lane[1]))return [];
  return roads.filter(r=>r.count===lane[1]).map(r=>({half:0,way:1,centre:r.centre.map((_,i)=>at(r,i,r.offset+(lane[0]-.5-r.count/2)*LANE))}));
}
/** Whether another road crosses at a place, there are no lines then. roads: [{centre, half}] */
export function crossings(roads){
  const cells=new Map();
  for(const {centre,half} of roads)for(let i=1;i<centre.length;i++){
    const a=centre[i-1],b=centre[i],piece=[a[0],a[1],b[0]-a[0],b[1]-a[1],half],cell=[Math.floor((a[0]+b[0])/2/CELL),Math.floor((a[1]+b[1])/2/CELL)].join();
    if(cells.has(cell))cells.get(cell).push(piece);else cells.set(cell,[piece]);
  }
  return (p,course)=>{
    const n=Math.floor(p[0]/CELL),e=Math.floor(p[1]/CELL);
    for(let i=n-1;i<=n+1;i++)for(let j=e-1;j<=e+1;j++)for(const [a,b,dn,de,half] of cells.get(i+','+j)||[]){
      const size=Math.hypot(dn,de);if(size<.1||Math.abs(Math.sin(Math.atan2(de,dn)-course))<.5)continue;
      const t=Math.max(0,Math.min(1,((p[0]-a)*dn+(p[1]-b)*de)/size/size));
      if(Math.hypot(a+dn*t-p[0],b+de*t-p[1])<half+2)return true;
    }
    return false;
  };
}
/** Triangles as [north, east, 0, ...]. ground: surfaces and their lines, the upper roads last. over: lines on our route. */
export function laneShapes(roads,others,route=[],{main,plain,line,mainLine,centre,taken}){
  const ground={points:[],colors:[]},over={points:[],colors:[]},cross=crossings(others);
  const quad=(to,a,b,c,d,color)=>{for(const p of [a,b,d,a,d,c]){to.points.push(p[0],p[1],0);to.colors.push(...color);}};
  for(const r of roads){
    const left=r.offset-r.count*LANE/2,right=r.offset+r.count*LANE/2;
    for(let i=1;i<r.centre.length;i++)quad(ground,at(r,i-1,left),at(r,i-1,right),at(r,i,left),at(r,i,right),r.main?main:plain);
    const way=[0];for(let i=1;i<r.centre.length;i++)way.push(way[i-1]+Math.hypot(r.centre[i][0]-r.centre[i-1][0],r.centre[i][1]-r.centre[i-1][1]));
    const total=way.at(-1);let k=1;
    const place=(d,away)=>{while(k<way.length-1&&way[k]<d)k++;while(k>1&&way[k-1]>d)k--;const t=(d-way[k-1])/(way[k]-way[k-1]||1),a=at(r,k-1,away),b=at(r,k,away);return [a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];};
    for(let d=GAP/2;d+DASH<total;d+=DASH+GAP){
      const from=place(d,r.offset),to=place(d+DASH,r.offset),middle=[(from[0]+to[0])/2,(from[1]+to[1])/2];
      if(cross(middle,Math.atan2(to[1]-from[1],to[0]-from[0])))continue;
      const ours=route.length>1&&besideRoute([middle],route,ON_ROUTE),target=ours?over:ground;
      for(let n=1;n<r.count;n++){const away=r.offset+(n-r.count/2)*LANE;quad(target,place(d,away-MARK),place(d,away+MARK),place(d+DASH,away-MARK),place(d+DASH,away+MARK),ours?taken:r.main?mainLine:line);}
      if(!r.oneway){const end=Math.min(total,d+DASH+GAP);quad(target,place(d,-MARK),place(d,MARK),place(end,-MARK),place(end,MARK),centre);}
    }
  }
  return {ground,over};
}
