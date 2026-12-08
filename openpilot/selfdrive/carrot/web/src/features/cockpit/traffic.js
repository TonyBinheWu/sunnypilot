const faultFlags = ['canError', 'radarFault', 'wrongConfig', 'radarUnavailableTemporary'];

function fresh(sample, stamp, now) {
  return sample && !sample._sourceInvalid && Number.isFinite(stamp) && now >= stamp && now - stamp <= 500;
}

function near(a, b) {
  return Math.abs(a.x - b.x) < 2 && Math.abs(a.y - b.y) < 1.2;
}

// Match the bounds, axes and observation priority of C4 reality_scene.vehicle_points.
export function cockpitTraffic(model, radar, stamps, now, tracks = [], car = null, corners = []) {
  const vehicles = [];
  function add(id, x, y, rearRadar=false, radarId=null, measured=false) {
    if (!Number.isFinite(x) || !Number.isFinite(y) || (rearRadar ? x < -26 || x >= 1 : x < (measured ? 0 : 1) || x > 110) || Math.abs(y) > 18) return;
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
      if (lead?.status !== true || !Number.isFinite(lead.yRel)) return;
      const trackId = lead.radar === true && Number.isInteger(lead.radarTrackId) && lead.radarTrackId > 0 ? lead.radarTrackId : null;
      add(id, lead.dRel, -lead.yRel, lead.radar===true && lead.dRel<0, trackId, lead.radar===true);
    }
    for (const slot of ['leadOne', 'leadTwo']) addLead(slot, radar[slot]);
    for (const slot of ['leadsCenter', 'leadsLeft', 'leadsRight']) {
      (radar[slot] || []).slice(0, 24).forEach((lead, index) => addLead(slot + index, lead));
    }
  }
  if (fresh(model, stamps.modelV2, now)) {
    (model.leadsV3 || []).forEach((lead, index) => {
      if (lead?.prob > 0.5) add('model' + index, lead.x?.[0], lead.y?.[0]);
    });
  }
  corners.forEach(([x,y], index) => add('corner' + index, x, y, x < 1));
  const observations = tracks.filter(t => !['native_lead_reference', 'driving_model_lead'].includes(t.origin));
  const classified = observations.filter(t => ['car','bus','truck','motorcycle','bicycle'].includes(t.kind) && t.state === 'confirmed');
  const rearMatches = new Set();
  const remaining = vehicles.filter(v => {
    const match = classified.find(t => near(t, v));
    if (match && v.rearRadar) rearMatches.add(match);
    return !match;
  });
  const visible = observations.filter(t => t.state !== 'predicted' || !remaining.some(v => near(t, v)));
  return [...visible.map(t => rearMatches.has(t) ? {...t, rearRadar: true} : t), ...remaining].sort((a, b) => b.x - a.x);
}
