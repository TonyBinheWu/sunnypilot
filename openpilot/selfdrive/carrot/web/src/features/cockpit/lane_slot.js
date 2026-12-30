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
