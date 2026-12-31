const faultFlags = ['canError', 'radarFault', 'wrongConfig', 'radarUnavailableTemporary'];

function fresh(sample, stamp, now) {
  return sample && !sample._sourceInvalid && Number.isFinite(stamp) && now >= stamp && now - stamp <= 500;
}

function near(a, b) {
  return Math.abs(a.x - b.x) < 2 && Math.abs(a.y - b.y) < 1.2;
}

const carBodies = new Set(['van','car','vehicle','truck','bus']);
const sceneKinds = new Set(['car','van','bus','truck','person','motorcycle','bicycle']);
const RADAR_TO_CAMERA = 1.52;
export const REAR_RANGE = 60; // m, vehicles behind from the corner radars' object lists

function nearest(points, target, compatible = () => true) {
  let best = -1, distance = Infinity;
  for (let i=0; i<points.length; i++) {
    const p=points[i];
    if (!compatible(p) || !near(p,target)) continue;
    const d=(p.x-target.x)**2+(p.y-target.y)**2;
    if(d<distance){best=i;distance=d;}
  }
  return best;
}

// Match the bounds, axes and observation priority of C4 reality_scene.vehicle_points.
export function cockpitTraffic(model, radar, stamps, now, tracks = [], car = null, corners = [], sceneObjects = null, signalHeads = [], headings = [], standingRadar = []) {
  const vehicles = [];
  function add(id, x, y, rearRadar=false, radarId=null, measured=false) {
    if (!Number.isFinite(x) || !Number.isFinite(y) || (rearRadar ? x < -REAR_RANGE || x >= 1 : x < (measured ? 0 : 1) || x > 110) || Math.abs(y) > 18) return;
    const point = {id: radarId === null ? id : `radar:${radarId}`, x, y, kind: 'unknown', nativeVehicleMarker: true, ...(rearRadar ? {rearRadar:true} : {})};
    const match = vehicles.find(other => radarId !== null && other.id === point.id ||
      near(point, other) && (radarId === null || !other.id.startsWith('radar:')));
    if (!match) vehicles.push(point);
    else if (radarId !== null) match.id = point.id;
  }
  if (fresh(car, stamps.carState, now) && car.canValid && !car.canTimeout) {
    for (const [prefix, sign] of [['displayRearLeft', -1], ['displayRearRight', 1]]) {
      const d=car[prefix+'Distance'], y=car[prefix+'Lateral'];
      if (d>0 && d<=26 && y>0 && y<=13) add(prefix,-d,sign*y,true);
    }
  }
  if (fresh(radar, stamps.radarState, now) && !faultFlags.some(flag => radar.radarErrors?.[flag])) {
    function addLead(id, lead) {
      if (lead?.status !== true || (sceneObjects !== null && lead.radar !== true) || !Number.isFinite(lead.yRel)) return;
      const trackId = lead.radar === true && Number.isInteger(lead.radarTrackId) && lead.radarTrackId > 0 ? lead.radarTrackId : null;
      add(id, lead.dRel, -lead.yRel, lead.radar===true && lead.dRel<0, trackId, lead.radar===true);
    }
    for (const slot of ['leadOne', 'leadTwo']) addLead(slot, radar[slot]);
    for (const slot of ['leadsCenter', 'leadsLeft', 'leadsRight']) {
      (radar[slot] || []).slice(0, 24).forEach((lead, index) => addLead(slot + index, lead));
    }
  }
  if (sceneObjects === null && fresh(model, stamps.modelV2, now)) {
    (model.leadsV3 || []).forEach((lead, index) => {
      if (lead?.prob > 0.5) add('model' + index, lead.x?.[0], lead.y?.[0]);
    });
  }
  corners.forEach(([x,y], index) => add('corner' + index, x, y, x < 1));
  const observations = tracks.filter(t => !['native_lead_reference', 'driving_model_lead'].includes(t.origin));
  const camera = [];
  for(const [index,row] of (sceneObjects || []).slice(0,48).entries()){
    if(!Array.isArray(row))continue;
    const [kind,forward,y,heading,radarKey]=row;
    const linked=sceneKinds.has(kind) && typeof radarKey==='string' && /^(?:radar|frontRadar|corner180|corner235|corner430|handover):[0-9]+$/.test(radarKey);
    if(!sceneKinds.has(kind)||!Number.isFinite(forward)||forward<(linked?-REAR_RANGE+RADAR_TO_CAMERA:1)||forward>(linked?110+RADAR_TO_CAMERA:65)||!Number.isFinite(y)||Math.abs(y)>18)continue;
    const point={id:`device:${index}`, origin:'device_scene', state:'confirmed', kind, x:forward-RADAR_TO_CAMERA,y};
    if(linked){
      point.id=radarKey;
      point.measuredClass=true;
      point.radarSpeed=Number.isFinite(row[6])?row[6]:0;
      if(point.x<0)point.rearRadar=true;
    }
    if(Number.isFinite(heading))point.heading=heading;
    // The browser may independently track this object. Consume at most one
    // compatible track, keeping a rider separate from their motorcycle.
    const i=nearest(observations,point,t=>t.kind===kind||t.kind==='unknown'||
      (carBodies.has(t.kind)&&carBodies.has(kind)));
    if(i>=0){
      const sibling=observations.splice(i,1)[0];
      if(!linked)point.id=`device-browser:${sibling.id}`;
    }
    camera.push(point);
  }
  // Poles, rails and parked cars that only the front radar reports tell nothing about a vehicle that happens to be as far away.
  const standing=new Set((standingRadar||[]).map(id=>`radar:${id}`));
  const visible=[];
  for(const track of [...camera,...observations]){
    if(track.state==='confirmed' && sceneKinds.has(track.kind)){
      const exact=track.measuredClass && !track.id.startsWith('handover:') ? vehicles.findIndex(v=>v.id==='radar:'+track.id.split(':')[1] &&
        Math.abs(v.x-track.x)<2+.35*Math.abs(track.radarSpeed) && Math.abs(v.y-track.y)<1.2) : -1;
      const i=exact>=0 ? exact : nearest(vehicles,track,v=>track.measuredClass ? !v.id.startsWith('radar:') : !standing.has(v.id));
      if(i>=0){
        const match=vehicles.splice(i,1)[0];
        const aligned=track.origin==='device_scene' && (!track.measuredClass || exact>=0)?{...track,x:match.x,y:match.y,ranged:true}:track;
        visible.push(match.rearRadar?{...aligned,rearRadar:true}:aligned);
      }else visible.push(track);
    }else if((sceneObjects===null || track.kind!=='unknown') &&
             (track.state!=='predicted' || !vehicles.some(v=>near(v,track))))visible.push(track);
  }
  // Which way a vehicle points comes from the way it has driven, if the camera has not measured it.
  for(const list of [visible,vehicles])list.forEach((v,i)=>{
    if(Number.isFinite(v.heading)||!(v.kind==='unknown'||carBodies.has(v.kind)||v.kind==='motorcycle'||v.kind==='bicycle'))return;
    let best=null,distance=Infinity;
    for(const [x,y,angle] of headings||[]){
      const d=Math.hypot(x-v.x,1.5*(y-v.y));
      if(Math.abs(x-v.x)<2.5&&Math.abs(y-v.y)<1.2&&d<distance){best=angle;distance=d;}
    }
    if(best!==null)list[i]={...v,heading:best};
  });
  for(const [i,row] of signalHeads.entries()){
    if(!Array.isArray(row))continue;
    const [d,y,height,horizontal,color,fraction]=row;
    if(!Number.isFinite(d)||d<=2||d>=95||!Number.isFinite(y)||Math.abs(y)>=28||
       !Number.isFinite(height)||height<2||height>12||typeof horizontal!=='boolean'||
       !['unknown','green','yellow','red'].includes(color)||!Number.isFinite(fraction)||fraction<0||fraction>1)continue;
    visible.push({id:`head:${i}`,kind:'traffic light',origin:'device_signal',state:'confirmed',
      x:d-RADAR_TO_CAMERA,y,height,horizontal,color,fraction});
  }
  return [...visible,...vehicles.filter(v=>!standing.has(v.id))].sort((a,b)=>b.x-a.x);
}


// Only the renderer chooses an illustrative sedan for an unclassified vehicle.
export const cockpitDisplayTraffic = cockpitTraffic;
