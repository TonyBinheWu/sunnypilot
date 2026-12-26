// Words and numbers of the navigation. Written in Traditional Chinese, translated by tr().
export const KINDS=Object.freeze({charge:'充電站',fuel:'加油站',parking:'停車場',shop:'超商',rest:'休息站'});
export const ROUTE_NAMES=Object.freeze({fast:'最快',free:'不走國道',short:'距離最短'});
export const ICONS=Object.freeze({
  home:'M3 11 12 4l9 7M6 9.500V20h12V9.500',work:'M6 8h12a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2ZM9 8V5h6v3',
  charge:'M13 3 6 13h5l-1 8 8-11h-6z',fuel:'M5 21V5a2 2 0 0 1 2-2h5a2 2 0 0 1 2 2v16M3 21h13M5 10h9m0 2h2a2 2 0 0 1 2 2v3a1.500 1.500 0 0 0 3 0V9l-3-3',
  parking:'M6 4h12a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Zm4 13V8h3a2.600 2.600 0 0 1 0 5.200h-3',shop:'M4 9h16l-1-4H5zM5 9v11h14V9M10 20v-5h4v5',
  rest:'M4 9h12v3a6 6 0 0 1-12 0zM16 10h2a2 2 0 0 1 0 5h-2M7 5v1M11 4v2',clock:'M12 4a8 8 0 1 1 0 16 8 8 0 0 1 0-16ZM12 8v4l3 2',star:'m12 4 2.500 5.200 5.700.8-4.100 4 1 5.700-5.100-2.700-5.100 2.700 1-5.700-4.100-4 5.700-.8z',
  x:'M6 6l12 12M18 6 6 18',plus:'M12 5v14M5 12h14',pencil:'M5 19l1-4L16 5l3 3L9 18Z',
  all:'M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5',voice:'M4 10v4h4l5 4V6L8 10zM17 9a4 4 0 0 1 0 6',along:'M15 15l6 6M10 17a7 7 0 1 1 0-14 7 7 0 0 1 0 14Z',more:'M5 6h14M5 12h14M5 18h14'});

/** Seconds in words: 32 分, 1 時 5 分. */
export function minutes(seconds){
  const m=Math.max(1,Math.round(seconds/60));
  return m<60?m+' 分':Math.floor(m/60)+' 時 '+m%60+' 分';
}
export function far(metres,metric=true){
  if(!Number.isFinite(metres))return '';
  if(!metric)return (metres/1609.344).toFixed(metres<16000?1:0)+' 英里';
  return metres<950?Math.max(10,Math.round(metres/50)*50)+' 公尺':(metres/1000).toFixed(metres<100000?1:0)+' 公里';
}
/** The name and, apart from it, where it is: 日月潭，南投縣魚池鄉 */
export function nameOf(place){
  const [name,...rest]=String(place?.place_name||'').split('，');
  return {name:name||'目的地',area:place?.area||rest.join('，')};
}
const road=(r,lang)=>r.kind==='freeway'?(lang==='en'?'Freeway '+r.name:lang==='ko'?r.name+'번 고속도로':'國道 '+r.name.replace(/\D/g,'')+' 號'+r.name.replace(/\d/g,''))
  :r.kind==='road'?(lang==='en'?'Road '+r.name:lang==='ko'?r.name+'번 도로':(/^\d{3}/.test(r.name)?'縣道 ':'台 ')+r.name+(/^\d{3}/.test(r.name)?'':' 線')):r.name;
export function routeNote(route,lang='zh-tw'){
  const via=(route.roads||[]).map(r=>road(r,lang)).join(lang==='en'||lang==='ko'?', ':'、');
  const toll={'zh-tw':['有收費','不收費'],zh:['有收费','不收费'],en:['tolls','no tolls'],ko:['유료','무료']}[lang]||['有收費','不收費'];
  const go={'zh-tw':'走'+via,zh:'走'+via.replaceAll('國','国').replaceAll('號','号').replaceAll('線','线').replaceAll('縣','县'),en:'via '+via,ko:via}[lang]||via;
  return [via&&go,toll[route.toll?0:1]].filter(Boolean).join(lang==='en'||lang==='ko'?', ':'，');
}
export const samePlace=(a,b)=>!!a&&!!b&&Math.abs(a.latitude-b.latitude)<4e-4&&Math.abs(a.longitude-b.longitude)<4e-4;
export const onlyPlace=p=>({latitude:p.latitude,longitude:p.longitude,place_name:p.place_name});
export function icon(doc,name){
  const NS='http://www.w3.org/2000/svg',svg=doc.createElementNS(NS,'svg'),path=doc.createElementNS(NS,'path');
  svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');path.setAttribute('d',ICONS[name]);svg.append(path);return svg;
}
