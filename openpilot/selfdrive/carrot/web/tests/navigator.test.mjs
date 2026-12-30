import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {ICONS,KINDS,ROUTE_NAMES,far,minutes,nameOf,onlyPlace,routeNote,samePlace,spokenPlace} from '../src/features/navigator/format.js';
import {createPlanMap} from '../src/features/navigator/plan_map.js';
import {TURN_ICONS} from '../src/features/cab/turn_icons.js';
import {TURN_WORDS} from '../src/features/cab/route.js';
import {installNavKeyboard} from '../src/features/cockpit/nav_keyboard.js';

const read=name=>readFileSync(new URL('../'+name,import.meta.url),'utf8');

test('times and distances are short words',()=>{
  assert.equal(minutes(20),'1 分');assert.equal(minutes(1940),'32 分');assert.equal(minutes(11873),'3 時 18 分');assert.equal(minutes(3599),'1 時 0 分');
  assert.equal(far(3),'10 公尺');assert.equal(far(512),'500 公尺');assert.equal(far(45847),'45.8 公里');assert.equal(far(348793),'349 公里');assert.equal(far(1609.344,false),'1.0 英里');assert.equal(far(undefined),'');
});
test('a route tells its main roads and the toll in the language of the page',()=>{
  const route={toll:true,roads:[{kind:'freeway',name:'1'},{kind:'freeway',name:'3甲'}]};
  assert.equal(routeNote(route),'走國道 1 號、國道 3 號甲，有收費');assert.equal(routeNote(route,'en'),'via Freeway 1, Freeway 3甲, tolls');
  assert.equal(routeNote({toll:false,roads:[{kind:'road',name:'15'},{kind:'road',name:'108'},{kind:'name',name:'忠孝東路'}]}),'走台 15 線、縣道 108、忠孝東路，不收費');
  assert.equal(routeNote({toll:false,roads:[]}),'不收費');assert.match(routeNote(route,'zh'),/国道 1 号/);
});
test('places keep only what the device needs',()=>{
  assert.deepEqual(nameOf({place_name:'日月潭，南投縣魚池鄉'}),{name:'日月潭',area:'南投縣魚池鄉'});assert.deepEqual(nameOf({place_name:'小七',area:'大安區'}),{name:'小七',area:'大安區'});assert.equal(nameOf(null).name,'目的地');
  assert.deepEqual(onlyPlace({latitude:1,longitude:2,place_name:'x',extra_s:5,area:'y'}),{latitude:1,longitude:2,place_name:'x'});
  assert.ok(samePlace({latitude:25,longitude:121},{latitude:25.0001,longitude:121.0001}));assert.ok(!samePlace({latitude:25,longitude:121},{latitude:25.001,longitude:121}));assert.ok(!samePlace(null,{latitude:1,longitude:1}));
});
test('every kind of place, route and turn has its sign and the page all its parts',()=>{
  for(const k of ['home','work','clock','star','x','plus','pencil','all','voice','along','more',...Object.keys(KINDS)])assert.ok(ICONS[k],k);
  assert.deepEqual(Object.keys(ROUTE_NAMES),['fast','free','short']);for(const k of Object.keys(TURN_WORDS))assert.ok(TURN_ICONS[k],k);
  const page=read('navigator.html'),script=read('src/entries/navigator.js');
  for(const [,id] of script.matchAll(/\$\('(\w+)'\)/g))if(id!=='navKeyboard')assert.ok(page.includes(`id="${id}"`),id);
  const cab=read('cab.html');for(const id of ['tripBar','tripAll','tripVoice','tripAlong','tripMore','tripEnd','tripArrival','tripTime','tripWay','then'])assert.ok(cab.includes(`id="${id}"`),id);
  // The classic cockpit still opens the page it was made for
  assert.match(read('cockpit.html'),/src="\/navigation\?classic=1&/);
  // Warnings of the device stay above the page
  assert.match(read('css/cab.css'),/\[data-panel=search\] \.cab-stage\{z-index:4\}/);
});
test('the map shows the routes, the chosen one on top, and leaves the covered edge free',()=>{
  const added=[],fits=[];const layer=(kind,at,options)=>{const l={kind,at,options,addTo(){added.push(l);return l;},on(){return l;},getElement:()=>null};return l;};
  const map={setView(){return map;},on(){},getCenter:()=>({lat:25,lng:121}),getSize:()=>({x:1280,y:720}),removeLayer:l=>added.splice(added.indexOf(l),1),fitBounds:(b,o)=>fits.push([b,o]),remove(){}};
  const L={map:()=>map,tileLayer:u=>layer('tile',u),marker:(a,o)=>layer('pin',a,o),divIcon:o=>o,polyline:(p,o)=>layer('line',p,o),latLngBounds:p=>p};
  const chosen=[],plan=createPlanMap({L},{},{select:id=>chosen.push(id)}),car={latitude:25,longitude:121},end={latitude:25.1,longitude:121.2};
  const routes=[{id:'fast',text:'32 分',on:true,coordinates:[[121,25],[121.1,25],[121.2,25.1]]},{id:'free',text:'52 分',on:false,coordinates:[[121,25],[121.1,25.2],[121.2,25.1]]}];
  plan.show({car,end,routes,room:{left:584,right:0,top:0,bottom:0}});
  const lines=added.filter(l=>l.kind==='line').map(l=>l.options.className);assert.deepEqual(lines,['plan-route edge','plan-route','plan-route on-edge','plan-route on']);
  const pins=added.filter(l=>l.kind==='pin');assert.equal(pins.length,4);assert.deepEqual(pins[0].at,[25.2,121.1]); // the time stands where that way is on its own
  assert.equal(fits.at(-1)[1].paddingTopLeft[0],624);
  plan.show({car,pins:[{place:end,text:'1',action(){}}]});assert.equal(added.filter(l=>l.kind!=='tile').length,2);
  plan.stop();
});
test('the keyboard works on a page without the favourites form',()=>{
  const ids={},shown=[];
  const node=(id='')=>({id,value:'',dataset:{},children:[],handlers:{},maxLength:200,selectionStart:0,selectionEnd:0,setAttribute(){},append(...n){this.children.push(...n);},replaceChildren(...n){this.children=n;},
    addEventListener(t,f){this.handlers[t]=f;},dispatchEvent(){},focus(){},blur(){},click(){},setSelectionRange(){}});
  for(const id of ['query','form','mapConfig','search'])ids[id]=node(id);
  const doc={getElementById:id=>ids[id]||null,createElement:()=>node(),body:{classList:{contains:()=>true}},defaultView:{innerWidth:1280,addEventListener(){},Event:class{},MutationObserver:class{observe(){}}}};
  const keys=installNavKeyboard(doc,{host:node('host'),changed:on=>shown.push(on)});
  keys.open();assert.deepEqual(shown,[true]);assert.equal(keys.back(),true);assert.deepEqual(shown,[true,false]);assert.equal(keys.back(),false);
});

test('spoken words become a place, a kind or a search',()=>{
  for(const t of ['回家','導航回家','帶我回家。','家','home'])assert.deepEqual(spokenPlace(t),{spot:'home'},t);
  for(const t of ['去公司','上班','work'])assert.deepEqual(spokenPlace(t),{spot:'work'},t);
  assert.deepEqual(spokenPlace('附近的充電站'),{kind:'charge'});assert.deepEqual(spokenPlace('找最近的加油站'),{kind:'fuel'});
  assert.deepEqual(spokenPlace('幫我導航到台北101。'),{query:'台北101'});assert.deepEqual(spokenPlace('我要去家樂福'),{query:'家樂福'});
  assert.deepEqual(spokenPlace('到'),{query:'到'});assert.deepEqual(spokenPlace(null),{query:''});
});
