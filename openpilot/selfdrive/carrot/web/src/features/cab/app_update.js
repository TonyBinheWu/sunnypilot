// Cockpit apps from 0.8.8 ask about a new version by themselves. Earlier ones only checked behind their
// own menu, so their users are asked here once a day, while parked.
const KEY='carrot_cab_app_later',DAY=864e5;
/** true, or false for a car that may move. The app asks the same before it covers the page. */
export function parkedNow(car,device){
  if(car)return Number.isFinite(car.vEgo)&&Math.abs(car.vEgo)<.1&&car.gearShifter==='park';
  return device?.started===false;
}
export function createAppUpdate(target,now=()=>Date.now()){
  // The app adds this style to the page; a browser does not have it.
  const oldApp=()=>{const mark=target.document.getElementById('carrot-cockpit-viewport');return !!mark&&!mark.selfUpdate;};
  const put=()=>{try{return Number(target.localStorage.getItem(KEY))||0;}catch{return 0;}};
  let closed=false;
  return {
    due(parked){const at=put(),t=now();return !closed&&parked&&oldApp()&&(t<at||t-at>=DAY);},
    later(){closed=true;try{target.localStorage.setItem(KEY,String(now()));}catch{}},
  };
}
