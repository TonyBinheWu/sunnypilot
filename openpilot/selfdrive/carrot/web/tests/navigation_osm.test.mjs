import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFile} from 'node:fs/promises';
const source=await readFile(new URL('../js/pages/navigation_osm.js',import.meta.url),'utf8');
const settle=()=>new Promise(r=>setImmediate(r));
function fixture(installed=null){
 const elements=new Map(),calls=[],timers=[],layers=[],listeners={};let visible=true;
 const element=id=>{if(!elements.has(id))elements.set(id,{hidden:false,dataset:{},toggleAttribute(k,v){this[k]=!!v;},setAttribute(k,v){this[k]=v;}});return elements.get(id);};
 let center;
 const map={getCenter:()=>center,setView(p,z){center={lat:p[0],lng:p[1]};calls.push(['center',p,z]);return this;},getZoom:()=>16,on:(e,f)=>listeners[e]=f,removeLayer:l=>calls.push(['remove',l]),invalidateSize(){}};
 const tileEvents={};
 const layer={on(name,action){tileEvents[name]=action;return this;},addTo(){return this;}};
 const route={addTo(){return this;},setLatLngs(points){layers.push(points);}};
 let view={position:{lat:25,lng:121},route_id:1,coordinates:[[121,25],[121.1,25.1]]};
 const target={document:{hidden:false,getElementById:element},window:{addEventListener(){}},AbortController,setTimeout:f=>{timers.push(f);return f;},clearTimeout(){},L:{map:()=>map,control:{zoom:()=>layer},tileLayer:(url,options)=>{calls.push(['tiles',url,options]);return layer;},polyline:()=>route,divIcon:spec=>spec,marker:(point,options)=>({addTo(){calls.push(['marker',options.icon]);return this;},setIcon(icon){calls.push(['icon',icon]);},setLatLng(p){calls.push(['point',p]);}}),circleMarker:(p)=>({addTo(){calls.push(['point',p]);return this;}})},fetch:async url=>{calls.push(['fetch',url]);return {ok:true,json:async()=>url.endsWith('/config')?{osm_tile_url:'/fixture-osm/{z}/{x}/{y}.png'}:view};}};
 if(installed)target.CarrotOfflineMap={start:()=>({info:()=>installed,refresh:async()=>{},layer:()=>{calls.push(['local',installed.version]);return layer;}})};
 vm.runInNewContext(source,target);
 const api=target.CarrotNavigationOsm.start({tr:(k,e)=>e,isVisible:()=>visible});
 return {api,calls,layers,timers,listeners,element,tileEvents,pan:(lat,lng)=>{center={lat,lng};listeners.moveend();},setVisible:v=>visible=v,setView:v=>view=v,next:async()=>{await timers.pop()();await settle();}};
}
test('OSM displays exactly the read-only route; model maps and destination writes are never requested',async()=>{
 const p=fixture();await settle();
 assert.deepEqual(JSON.parse(JSON.stringify(p.layers.at(-1))),[[25,121],[25.1,121.1]]);
 assert.ok(p.calls.some(c=>c[0]==='tiles'&&c[1].startsWith('/fixture-osm/')));
 assert.ok(p.calls.filter(c=>c[0]==='fetch').every(c=>['/api/navigation/config','/api/navigation/route_view'].includes(c[1])));
 const options=p.calls.find(c=>c[0]==='tiles')[2];assert.equal(options.keepBuffer,0);assert.equal(options.referrerPolicy,'strict-origin-when-cross-origin');
 p.setView({position:null,coordinates:[],route_id:0});await p.next();assert.equal(p.layers.at(-1).length,0);
});
test('hidden view stops polling; manual pan stops follow and the current-position action restores it',async()=>{
 const p=fixture();await settle();p.listeners.dragstart();assert.equal(p.element('mapFollow').hidden,false);
 const before=p.calls.filter(c=>c[0]==='center').length;await p.next();assert.equal(p.calls.filter(c=>c[0]==='center').length,before);
 p.element('mapFollow').onclick();assert.equal(p.element('mapFollow').hidden,true);
 p.setVisible(false);const reads=p.calls.filter(c=>c[0]==='fetch').length;await p.next();assert.equal(p.calls.filter(c=>c[0]==='fetch').length,reads);
});
test('malformed or unbounded geometry is removed instead of drawing arbitrary coordinates',async()=>{
 const p=fixture();const value=p.api.normalize({position:{lat:NaN,lng:121},route_id:1,coordinates:[[121,25],[999,25]]});assert.equal(value.point,null);assert.equal(value.route.length,0);
 assert.equal(p.api.normalize({route_id:1,coordinates:Array(4097).fill([121,25])}).route.length,0);await settle();
});
test('turn and remaining-distance cards are sourced from fresh route data and removed on expiry',async()=>{
 const p=fixture();await settle();p.setView({position:{lat:25,lng:121},route_id:4,coordinates:[[121,25]],instruction:{text:'實際測試路',modifier:'left',distance:230,remaining_m:4500,remaining_s:370}});await p.next();
 assert.equal(p.element('mapManeuver').hidden,false);assert.equal(p.element('mapTurn').textContent,'230 m');assert.equal(p.element('mapDirection').textContent,'Turn left');assert.equal(p.element('mapRemaining').textContent,'4.5 km · 7 min');assert.equal(p.element('mapRoad').textContent,'實際測試路');
 p.setView({position:null,coordinates:[],route_id:0});await p.next();assert.equal(p.element('mapManeuver').hidden,true);assert.equal(p.element('mapTrip').hidden,true);
});

test('course marker reuses its layer and clears the direction when heading is absent',async()=>{
 const p=fixture();await settle();
 for(const bearing of [90,90,361]){
   p.setView({position:{lat:25.1,lng:121,bearing},route_id:0});await p.next();
 }
 assert.equal(p.calls.filter(c=>c[0]==='marker').length,1);
 const icons=p.calls.filter(c=>c[0]==='icon').map(c=>c[1].html);
 assert.equal(icons.length,2);assert.match(icons[0],/rotate\(90deg\)/);assert.match(icons[1],/map-fix/);
 p.setView({position:null});await p.next();assert.ok(p.calls.some(c=>c[0]==='remove'));
});
async function courseAt(page,generated_at,lat,lng,bearing){
 page.setView({generated_at,position:lat===null?null:{lat,lng,bearing},route_id:0});
 await page.next();
 const icon=page.calls.filter(c=>c[0]==='icon'||c[0]==='marker').at(-1)[1].html;
 return icon.includes('map-fix')?null:Number(icon.match(/rotate\(([0-9.]+)deg\)/)[1]);
}

test('a stuck north reading follows observed travel in all four directions without an active route',async()=>{
 const p=fixture();await settle();
 assert.equal(await courseAt(p,100,25,121,0),0);
 assert.equal(await courseAt(p,101,25,121.00015,0),90);
 assert.equal(await courseAt(p,102,24.99985,121.00015,0),180);
 assert.equal(await courseAt(p,103,24.99985,121,0),270);
 assert.equal(await courseAt(p,104,25,121,0),0);
 assert.equal(await courseAt(p,105,25,121.00015,49.5),49.5);
 assert.equal(await courseAt(p,106,25,121.00015,0),0);
});

test('small steps accumulate, GPS jitter and duplicate samples do not redirect the marker',async()=>{
 const p=fixture();await settle();
 assert.equal(await courseAt(p,100,25,121,0),0);
 assert.equal(await courseAt(p,101,25,121.00005,0),0);
 assert.equal(await courseAt(p,102,25,121.0001,0),90);
 assert.equal(await courseAt(p,102,25,121.0001,0),90);
 assert.equal(await courseAt(p,103,25.00001,121.0001,0),90);
 assert.equal(await courseAt(p,104,25.00001,121.0001),null);
 assert.equal(await courseAt(p,105,25,121),270);
});

test('no direction inferred across a jump, stale fix, lost GPS or a hidden map',async()=>{
 const p=fixture();await settle();
 await courseAt(p,100,25,121,0);
 assert.equal(await courseAt(p,101,25.01,121),null);
 assert.equal(await courseAt(p,115,25.01,121.00015),null);
 await courseAt(p,116,null);
 assert.equal(await courseAt(p,117,25.01,121,0),0);
 p.setVisible(false);await p.next();p.setVisible(true);
 assert.equal(await courseAt(p,118,25.01,121.00015),null);
});

test('fork follows the specified side and an unknown maneuver does not imply straight ahead',async()=>{
 const p=fixture();await settle();
 for(const [type,modifier,label] of [['fork','slight right','Keep right'],['rotary','','Roundabout'],['invalid','','']]){
   p.setView({position:{lat:25,lng:121},route_id:1,instruction:{type,modifier,distance:200,remaining_m:300,remaining_s:35}});
   await p.next();assert.equal(p.element('mapDirection').textContent,label);assert.equal(p.element('mapTurnIcon').hidden,!label);
 }
});
test('tile failures stay visible across GPS updates until the affected tiles recover or leave',async()=>{
 const p=fixture();await settle();
 const a={},b={},status=p.element('mapStatus');
 p.tileEvents.tileerror({tile:a});p.tileEvents.tileerror({tile:b});
 await p.next();assert.match(status.textContent,/OSM tiles/);assert.equal(status.hidden,false);
 p.tileEvents.tileload({tile:a});assert.equal(status.hidden,false);
 p.setView({position:null});await p.next();assert.match(status.textContent,/GPS/);
 p.tileEvents.tileunload({tile:b});assert.match(status.textContent,/GPS/);
 p.setView({position:{lat:25,lng:121}});await p.next();assert.equal(status.hidden,true);
});

test('installed Taiwan package survives panning and replaces the online layer inside its bounds',async()=>{
 const p=fixture({bounds:[118,20,123,27],version:'1'});await settle();
 const source=()=>p.element('osmMap').dataset.basemap;
 assert.equal(source(),'offline');
 assert.ok(!p.calls.some(c=>c[0]==='tiles'));
 p.pan(24,121);assert.equal(p.calls.filter(c=>c[0]==='local').length,1);
 p.pan(35,139);assert.equal(source(),'online');assert.equal(p.calls.filter(c=>c[0]==='tiles').length,1);
 p.pan(25,121);assert.equal(source(),'offline');assert.equal(p.calls.filter(c=>c[0]==='local').length,2);
});
