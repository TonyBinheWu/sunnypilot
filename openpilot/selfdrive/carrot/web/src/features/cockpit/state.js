import {standing} from './parked_view.js';
export const SERVICES=Object.freeze(['carState','carControl','selfdriveState','carrotMan','modelV2','radarState','deviceState','liveParameters','livePose','liveCalibration']);
export const MODES=Object.freeze({1:'節能',2:'安全',3:'一般',4:'高速'});
export function createCockpitState(now=()=>performance.now()) {
  const samples=new Map();
  return {accept(frame){
    if(!SERVICES.includes(frame?.service)||!frame.decoded||!Number.isInteger(frame.sequence)||frame.sequence<0||frame.sequence>65535)return false;
    if(samples.get(frame.service)?.sequence===frame.sequence)return false;
    samples.set(frame.service,{value:frame.decoded,sequence:frame.sequence,at:now()});return true;
  },stamp(service){return samples.get(service)?.at??null;},get(service){
    const s=samples.get(service);
    if(!s || now()-s.at>1500 || s.value._sourceInvalid) return null;
    if(service==='carState' && (s.value.canValid===false || s.value.canTimeout)) return null;
    return s.value;
  },clear(){samples.clear();}};
}
export function telemetry(state){
  const cs=state.get('carState'),cc=state.get('carControl'),sd=state.get('selfdriveState'),cm=state.get('carrotMan');
  const number=(v,scale=1)=>typeof v==='number'&&Number.isFinite(v)&&v>=0?Math.round(v*scale):null;
  return {speed:cs?number(cs.vEgoCluster,3.6):null,setSpeed:cs?number(cs.vCruiseCluster):null,
    limit:cm&&cm.nRoadLimitSpeed>0?number(cm.nRoadLimitSpeed):null,gear:cs?.gearShifter||null,
    enabled:typeof sd?.enabled==='boolean'?sd.enabled:null,
    latActive:cs&&typeof cc?.latActive==='boolean'?cc.latActive:null,longActive:cs&&typeof cc?.longActive==='boolean'?cc.longActive:null,
    alert:sd?[sd.alertText1,sd.alertText2].filter(x=>typeof x==='string'&&x).join('\n'):'',
    parked:Boolean(cs&&cs.gearShifter==='park'&&standing(cs.vEgo)
      &&sd?.enabled===false&&cc?.latActive===false&&cc?.longActive===false)};
}

// Keep the two speed readouts live even when the scene's planner feed is idle.
export function compactInstruments(state, now) {
  const car = state.get('carState'), stamp = state.stamp('carState');
  if (!car || car.canValid === false || car.canTimeout || !Number.isFinite(stamp) || now < stamp || now - stamp > 500) {
    return {speedKph: null, cruiseKph: null};
  }
  const speed = car.vEgoCluster > 0 ? car.vEgoCluster : car.vEgo ?? car.vEgoCluster;
  const ceiling = car.vCruiseCluster;
  return {
    speedKph: Number.isFinite(speed) && (speed >= 0 || car.standstill) ? Math.max(0, speed) * 3.6 : null,
    cruiseKph: Number.isFinite(ceiling) && ceiling > 0 && ceiling < 255 ? ceiling : null,
  };
}

// The cockpit already owns a compact telemetry subscription independently of
// the camera session. Publish instruments through the existing HUD renderer.
export function cockpitHudPayload(state,isMetric=true,bridge=null,intent=undefined){
  const carState=state.get('carState');if(!carState)return null;
  const t=telemetry(state),raw={carState,liveParameters:state.get('liveParameters'),carControl:state.get('carControl'),selfdriveState:state.get('selfdriveState'),carrotMan:state.get('carrotMan')};
  const fields=bridge?.deriveVehicleHudPayload?.(raw)||{};
  const speeds = intent === undefined ? {vEgoKph:t.speed,vSetKph:t.setSpeed,speedLimitKph:t.limit} :
    {vEgoKph:intent?.speedKph ?? null,vSetKph:intent?.cruiseKph ?? null,speedLimitKph:intent?.limitKph ?? null};
  return {...fields,...speeds,lightingStateValid:carState.lightingStateValid===true,lowBeamOn:carState.lowBeamOn===true,highBeamOn:carState.highBeamOn===true,doorOpen:carState.doorOpen===true,isMetric,gear:fields.gear||({park:'P',drive:'D',reverse:'R',neutral:'N',sport:'S'})[t.gear]||null,lfaActive:t.latActive,tpms:carState.tpms,brakeLights:carState.brakeLights===true,leftBlinker:carState.leftBlinker===true,rightBlinker:carState.rightBlinker===true};
}
