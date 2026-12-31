// What the car answered when it was started: only what it told has a row. Display only.
import {kilometres} from './units.js';
const finite=Number.isFinite,WEAK=50; // % of the 12 V battery
/** {rows: [name, value], weak: the 12 V battery is low} */
export function startFacts(told,metric=true){
  const t=told||{},rows=[],warmth=c=>finite(c)?Math.round(metric?c:c*1.8+32)+'°':'—',wheels=t.tires||{},charge=t.twelve?.charge;
  if(finite(t.energy))rows.push(['剩餘電量',t.energy.toFixed(1)+' kWh']);
  if(finite(t.health))rows.push(['電池健康度',t.health.toFixed(1)+' %']);
  if(!finite(t.fuel)&&finite(t.fuel_share))rows.push(['油箱',Math.round(t.fuel_share)+' %']);
  if(finite(t.fuel))rows.push(['油箱',metric?t.fuel.toFixed(0)+' L':(t.fuel/3.785412).toFixed(1)+' gal']);
  if(finite(charge))rows.push(['小電瓶電量',Math.round(charge)+' %']);
  for(const [name,left,right] of [['胎溫 前','fl','fr'],['胎溫 後','rl','rr']])if(finite(wheels[left])||finite(wheels[right]))rows.push([name,warmth(wheels[left])+'  '+warmth(wheels[right])+(metric?' C':' F')]);
  // Sensors without a known wheel: only from the coldest to the warmest
  if(finite(wheels.low)&&finite(wheels.high))rows.push(['胎溫',(wheels.low===wheels.high?warmth(wheels.low):warmth(wheels.low)+' – '+warmth(wheels.high))+(metric?' C':' F')]);
  if(finite(t.odometer))rows.push(['總里程',Math.round(kilometres(t.odometer,metric)).toLocaleString('en-US')+(metric?' km':' mi')]);
  return {rows,weak:finite(charge)&&charge<WEAK};
}
