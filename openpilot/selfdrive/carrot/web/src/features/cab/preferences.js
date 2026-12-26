// Choices of this screen only. Each phone or box keeps its own.
export const CHOICES=Object.freeze({appearance:['device','light','dark'],alerts:['on','off'],text:['90','100','120','140'],edge:['0','2','4','7'],autolive:['off','on'],corner:['on','off']});
const NORMAL={appearance:'device',alerts:'on',text:'100',edge:'0',autolive:'off',corner:'on'},KEY='carrot_cab';
export function createCabPreferences(target){
  const values={...NORMAL};
  try{
    const saved=JSON.parse(target.localStorage.getItem(KEY)||'{}');
    for(const key of Object.keys(NORMAL))if(CHOICES[key].includes(saved[key]))values[key]=saved[key];
  }catch{}
  return {get:key=>values[key],set(key,value){
    if(!CHOICES[key]?.includes(value))return false;
    values[key]=value;try{target.localStorage.setItem(KEY,JSON.stringify(values));}catch{}
    return true;
  }};
}
