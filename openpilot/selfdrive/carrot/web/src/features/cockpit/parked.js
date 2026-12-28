// Parked vehicles stand in the middle of their space and along it. Which one stands where is decided by the device (ui/onroad/scene_parked.py).
const CAMERA=1.52,HALF={van:[2.5,1],truck:[2.6,1],bus:[2.6,1],motorcycle:[1.05,.4],bicycle:[.9,.3]};
const BODIES=new Set(['car','van','bus','truck','vehicle','unknown','motorcycle','bicycle']);

/** Whether a vehicle, measured from our front bumper, stands in this space. */
export function standsIn({corners,vehicle},{kind,x,y}){
  const c=Math.cos(vehicle.heading),s=Math.sin(vehicle.heading),[length,width]=HALF[kind]||[2.3,.9];
  const px=x+CAMERA+(x>=0?length*Math.abs(c)+width*Math.abs(s):0),[cx,cy]=[0,1].map(i=>corners.reduce((a,p)=>a+p[i],0)/4);
  const spread=(a,b)=>{const v=corners.map(p=>p[0]*a+p[1]*b);return (Math.max(...v)-Math.min(...v))/2;};
  return Math.abs((px-cx)*c+(y-cy)*s)<spread(c,s)+.5&&Math.abs((y-cy)*c-(px-cx)*s)<spread(-s,c)+.2;
}

/** The measured vehicles without those in a space, and one for every taken space instead. */
export function parkVehicles(tracks,spaces){
  const taken=(spaces||[]).filter(space=>space.vehicle);
  if(!taken.length)return tracks;
  return [...tracks.filter(o=>!BODIES.has(o.kind)||!taken.some(space=>standsIn(space,o))),
    ...taken.map(({id,corners,vehicle})=>({id:`parked:${id}`,trackingId:`parked:${id}`,origin:'device_scene',state:'confirmed',kind:vehicle.kind,heading:vehicle.heading,parked:true,
      x:corners.reduce((a,p)=>a+p[0],0)/4-CAMERA,y:corners.reduce((a,p)=>a+p[1],0)/4}))].sort((a,b)=>b.x-a.x);
}
