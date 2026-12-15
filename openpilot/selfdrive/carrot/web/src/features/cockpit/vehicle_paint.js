// New presets use the existing RGB wire format so older devices can read them.
export const paintPresetKeys=Object.freeze({
  '#897e78':'bn4',
  '#4e5d58':'cge',
  '#100f13':'abp',
  '#a5cbdc':'ice',
  '#1c3056':'navy',
  '#138786':'teal',
  '#742339':'wine',
  '#766593':'violet',
  '#e3b444':'gold',
});
export const VEHICLE_PAINTS=Object.freeze({
  white:'#e7edf4',silver:'#aab5c3',gray:'#616b78',black:'#242932',red:'#a72d39',blue:'#355d8b',green:'#526b61',beige:'#c9bda7',orange:'#c47a3d',
  ...Object.fromEntries(Object.keys(paintPresetKeys).map(hex=>[hex,hex])),
});
export function vehiclePaint(value){
  if(Object.hasOwn(VEHICLE_PAINTS,value))return value;
  return typeof value==='string'&&/^#[a-f0-9]{6}$/i.test(value)?value.toLowerCase():'white';
}
export function paintedVehicle(skin,value){
  const paintId=vehiclePaint(value);
  return {...skin,paint:VEHICLE_PAINTS[paintId]??paintId,paintId};
}
