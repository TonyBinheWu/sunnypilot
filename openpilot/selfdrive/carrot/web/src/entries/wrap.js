// The wrap center as a page of its own: for the phone, and for FormosaLink, which opens it through the device's web page.
import {createVehicleSkinCache} from '../features/cockpit/vehicle.js';
import {createWrapCenter} from '../features/cab/wrap_center.js';
import {pickLanguage,translate} from '../features/cab/i18n.js';

const asked=new URLSearchParams(location.search).get('lang'),lang=pickLanguage(asked||'auto',navigator.languages),tr=text=>translate(text,lang);
document.documentElement.lang={'zh-tw':'zh-Hant',zh:'zh-Hans'}[lang]||lang;document.title=tr('貼膜中心');
async function json(url,options){const r=await fetch(url,{cache:'no-store',...options});const value=await r.json().catch(()=>null);if(!r.ok||value?.ok===false)throw Error(value?.error||String(r.status));return value;}
const post=(url,value)=>json(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});
const skins=createVehicleSkinCache(window),center=createWrapCenter(document,window,{root:document.getElementById('wrap'),json,post,tr,found:()=>skins.current().id});
void center.show();let id='';
setInterval(()=>{skins.refresh?.();if(skins.current().id!==id){id=skins.current().id;center.redraw();}},1000);
