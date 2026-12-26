const MILE=1.609344;
/** metric: what the driver chose, or the device's own setting. */
export const isMetric=(choice,device)=>choice==='km'||choice!=='mi'&&device!==false;
export const speedIn=(kph,metric)=>Number.isFinite(kph)?metric?kph:kph/MILE:null;
export const kilometres=(km,metric)=>Number.isFinite(km)?metric?km:km/MILE:null;
export const LOW_TYRE=31; // psi, like the C3X and C4 screen
/** The device gives psi. {text, low} or null when the car does not say. */
export function tyre(psi,unit='psi'){
  if(!Number.isFinite(psi)||psi<5||psi>99)return null;
  return {text:unit==='bar'?(psi*.0689476).toFixed(1):String(Math.round(unit==='kpa'?psi*6.89476:psi)),low:psi<LOW_TYRE};
}
export const tyreUnit=unit=>unit==='kpa'?'kPa':unit;
