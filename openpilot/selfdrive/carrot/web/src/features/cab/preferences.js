// What this screen shows and where. The layout belongs to the driver and can be kept on the device; edge, driver and welcomed stay on this screen.
export const DOCK=Object.freeze(['map','scene','camera','music','trips','car','signal','settings']);
export const CARDS=Object.freeze(['trip','level','tyres','battery','distance','week','clock','road','link','devtemp','gputemp','music']);
export const MAX_DOCK=6;
export const CHOICES=Object.freeze({appearance:['device','light','dark'],alerts:['on','off'],text:['90','100','120','140'],autolive:['off','on'],corner:['on','off'],
  start:['map','scene','camera'],speed:['s','m','l'],side:['left','right'],accent:['blue','teal','purple','orange','red','grey'],lang:['auto','zh-tw','zh','en','ko'],
  units:['device','km','mi'],tyre:['psi','bar','kpa'],voice:['off','on'],parktalk:['on','off'],arrows:['on','off'],path:['rainbow','plain'],blind:['on','off'],
  edge:['0','2','4','7'],welcomed:['no','yes']});
const SCREEN=new Set(['edge','welcomed','driver']),KEY='carrot_cab';
const NORMAL=Object.freeze({appearance:'device',alerts:'on',text:'100',autolive:'off',corner:'on',start:'map',speed:'m',side:'left',accent:'blue',lang:'auto',
  units:'device',tyre:'psi',voice:'on',parktalk:'on',arrows:'on',path:'rainbow',blind:'on',edge:'0',welcomed:'no',driver:'',
  dock:['map','scene','camera','music','trips','settings'],cards:['trip','level','tyres'],live:['trip'],places:{},sizes:{}});
export const PRESETS=Object.freeze({
  simple:{dock:['map','camera','settings'],cards:['trip'],speed:'l',text:'120',places:{},sizes:{}},
  standard:{dock:NORMAL.dock,cards:NORMAL.cards,speed:'m',text:'100',places:{},sizes:{}},
  full:{dock:NORMAL.dock,cards:['trip','level','tyres','battery','distance','week','clock'],speed:'m',text:'100',places:{},sizes:{}}});

const list=(value,known,max)=>Array.isArray(value)?[...new Set(value.filter(x=>known.includes(x)))].slice(0,max):null;
/** Settings can always be reached, whatever was chosen. */
export function dockOf(value){const rows=(list(value,DOCK,DOCK.length)||NORMAL.dock).filter(x=>x!=='settings').slice(0,MAX_DOCK-1);return [...rows,'settings'];}
const part=n=>Number.isFinite(n)&&n>=0&&n<=1;
function clean(key,value){
  if(CHOICES[key])return CHOICES[key].includes(value)?value:undefined;
  if(key==='dock')return Array.isArray(value)?dockOf(value):undefined;
  if(key==='cards'||key==='live')return list(value,CARDS,CARDS.length)||undefined;
  if(key==='driver')return typeof value==='string'&&/^([0-9a-f]{12})?$/.test(value)?value:undefined;
  if(!value||typeof value!=='object'||Array.isArray(value))return undefined;
  if(key==='sizes')return Object.fromEntries(CARDS.filter(id=>['s','m','l'].includes(value[id])).map(id=>[id,value[id]]));
  if(key==='places')return Object.fromEntries(['wide','tall','live'].filter(m=>value[m]&&typeof value[m]==='object').map(m=>[m,
    Object.fromEntries(CARDS.filter(id=>Array.isArray(value[m][id])&&value[m][id].length===2&&value[m][id].every(part)).map(id=>[id,value[m][id].map(n=>Math.round(n*1e4)/1e4)]))]));
  return undefined;
}
/** changed(layout): the driver's part, after a choice was made here. */
export function createCabPreferences(target,changed=()=>{}){
  const values={...NORMAL};
  // Up to version 23 one switch showed the cards of the map on the live picture too
  const older=saved=>saved?.livecards==='on'&&!saved.live?{...saved,live:list(saved.cards,CARDS,CARDS.length)||NORMAL.cards}:saved;
  const take=given=>{const saved=older(given);for(const key of Object.keys(NORMAL)){const v=saved&&Object.hasOwn(saved,key)?clean(key,saved[key]):undefined;if(v!==undefined)values[key]=v;}};
  try{take(JSON.parse(target.localStorage.getItem(KEY)||'{}'));}catch{}
  const keep=()=>{try{target.localStorage.setItem(KEY,JSON.stringify(values));}catch{}};
  const layout=()=>Object.fromEntries(Object.entries(values).filter(([key])=>!SCREEN.has(key)));
  return {get:key=>values[key],layout,
    set(key,value){
      const v=key in NORMAL?clean(key,value):undefined;if(v===undefined)return false;
      values[key]=v;keep();if(!SCREEN.has(key))changed(layout());
      return true;
    },
    preset(name){if(!PRESETS[name])return false;Object.assign(values,structuredClone(PRESETS[name]));keep();changed(layout());return true;},
    /** Which preset the screen has now, '' when something was changed. */
    get shape(){const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);return Object.keys(PRESETS).find(n=>Object.entries(PRESETS[n]).every(([k,v])=>same(values[k],v)))||'';},
    /** The layout of another driver. Unknown or damaged parts become the normal ones. */
    use(saved){for(const key of Object.keys(NORMAL))if(!SCREEN.has(key))values[key]=structuredClone(NORMAL[key]);const {edge,welcomed,driver,...rest}=saved||{};take(rest);keep();},
  };
}
