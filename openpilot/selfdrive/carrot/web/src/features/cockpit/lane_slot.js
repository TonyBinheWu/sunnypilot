// The free place in the lane beside us that the device has found: it fades in and out and glides. Display only.
const clamp=(n,a,b)=>Math.max(a,Math.min(b,n)),finite=Number.isFinite;
const PHASES=['offer','go','wait'];
export function readSlot(value){
  if(!value||!['left','right'].includes(value.side)||!PHASES.includes(value.phase)||![value.ahead,value.right,value.heading].every(finite))return null;
  const lane=(Array.isArray(value.lane)?value.lane:[]).filter(row=>Array.isArray(row)&&row.length===3&&row.every(finite)).slice(0,12);
  return lane.length>1&&Math.abs(value.right)<8&&Math.abs(value.ahead)<60?{...value,lane}:null;
}
export function createSlotView(){
  let shown=null,level=0;
  return {update(value,dt){
    let next=readSlot(value);
    if(next&&shown&&level>0){
      if(next.side!==shown.side)next=null; // first the other side goes
      else{const k=1-Math.exp(-dt/.3);for(const key of ['ahead','right','heading'])next[key]=shown[key]+(next[key]-shown[key])*k;}
    }
    level=clamp(level+(next?dt:-dt)/.3,0,1);
    shown=next||(level>0?shown:null);
    return shown&&level>0?{...shown,level}:null;
  }};
}

// Somebody is in the blind spot, but the car does not say where: the place itself is marked, until a sensor measures a vehicle there.
// Same as on the C3X and C4 (ui/beside_zone.py).
const AREA=[-11,3],SIDE=[1.2,6],FADE=.25,STAY=.6;
export const ZONE_AT=-5; // m from our front bumper
export function createBesideZones(){
  const level={left:0,right:0},drawn={left:9,right:9};
  return {update(car,vehicles,dt){
    return ['left','right'].map(side=>{
      const sign=side==='left'?-1:1,near=vehicles.some(o=>o.kind!=='traffic light'&&(o.opacity??1)>.3&&o.x>AREA[0]&&o.x<AREA[1]&&sign*o.y>SIDE[0]&&sign*o.y<SIDE[1]);
      drawn[side]=near?0:drawn[side]+dt;
      const goal=car?.[side+'Blindspot']===true&&drawn[side]>STAY?1:0;
      level[side]+=clamp(goal-level[side],-dt/FADE,dt/FADE);
      return {side,y:sign*3.4,level:level[side]};
    }).filter(z=>z.level>0);
  }};
}
