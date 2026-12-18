// Display actual lamp state only. Deceleration alone is not a brake-light signal.
export function vehicleLamps(data,stale=false,at=0,skinId=null){
  if(stale)return {brake:false,left:false,right:false};
  const phase=Number.isFinite(at)?((at%1000)+1000)%1000:Infinity;
  const flash=phase<500;
  const left=data?.leftBlinker===true&&flash,right=data?.rightBlinker===true&&flash;
  // Share the indicator clock with the mirrors, rear clusters and frozen replays.
  const lamps={brake:data?.brakeLights===true,left,right};
  if(typeof data?.tailLights==='boolean')lamps.tail=data.tailLights;
  if(data?.lightingStateValid===true){
    lamps.lowBeam=data.lowBeamOn===true;
    lamps.highBeam=data.highBeamOn===true;
  }
  if(skinId==='sorento'&&Number.isFinite(phase)){
    // Hold the fully lit strip briefly. Zero blanks the signalling side's
    // running light during the dark half of a flash, without dimming the beams.
    const sweep=flash?Math.min(1,.08+phase/360):0;
    if(data?.leftBlinker===true)lamps.frontLeft=sweep;
    if(data?.rightBlinker===true)lamps.frontRight=sweep;
  }
  return lamps;
}

// -1 leaves the white guide available. Both WebGL renderers use this order.
export function frontLampLevels(lamps){
  return [lamps.frontLeft??(lamps.left?1:-1),lamps.frontRight??(lamps.right?1:-1),lamps.highBeam?1:0];
}
