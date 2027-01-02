import test from 'node:test';
import assert from 'node:assert/strict';
import {routeAhead,turnArrow} from '../src/features/cab/route.js';
import {countryOf,createMapHelp,mapHelp} from '../src/features/cab/map_help.js';
import {cardView} from '../src/features/cab/cards.js';
import {besideRoute} from '../src/features/drive/contents/vision/hud/osm_world.js';

const corner=[[0,0],[180,0],[180,400]],here=[0,0,0]; // north, then to the east

test('the white arrow goes through the turn, also when its distance is a little off',()=>{
  const ahead=routeAhead(corner,here);
  for(const told of [180,165,200]){
    const way=turnArrow(ahead,here,told);
    assert.ok(way.length>10,String(told));
    assert.ok(way[0][0]<150&&Math.abs(way[0][1])<1,'begins before the corner');
    assert.ok(way.at(-1)[1]>20&&Math.abs(way.at(-1)[0]-180)<1,'ends behind it');
  }
  assert.deepEqual(turnArrow(ahead,here,60),[],'no arrow where the road goes straight on');
  assert.deepEqual(turnArrow(ahead,here,null),[]);assert.deepEqual(turnArrow([],here,100),[]);
});

test('only buildings beside the route are drawn low',()=>{
  const house=(n,e)=>[[n,e],[n+15,e],[n+15,e+15],[n,e+15]];
  assert.equal(besideRoute(house(90,20),corner),true);assert.equal(besideRoute(house(90,80),corner),false);
  assert.equal(besideRoute(house(200,200),corner),true);assert.equal(besideRoute(house(90,20),[]),false);assert.equal(besideRoute(house(90,20),null),false);
});

test('the map says why it does not show and offers the download only while parked',()=>{
  assert.match(mapHelp('position',null).title,/GPS/);assert.equal(mapHelp('loading',null),null);assert.equal(mapHelp('',null),null);
  assert.equal(mapHelp('drawing',null).action,'camera');
  const none={stage:'idle',installed:null};
  assert.equal(mapHelp('tiles',none,{parked:true}).button,'下載離線地圖');assert.equal(mapHelp('tiles',none).button,'');
  assert.equal(mapHelp('tiles',{stage:'downloading',received:52428800,total:104857600,installed:null}).text,'50 MB / 100 MB');
  assert.match(mapHelp('tiles',{stage:'idle',installed:{country:'taiwan'}}).text,/不包含這裡/);
  assert.match(mapHelp('tiles',{stage:'space',installed:null},{parked:true}).text,/空間不足/);
  assert.equal(mapHelp('tiles',null,{parked:true}).button,'','the device did not tell, nothing is claimed');
  assert.equal(countryOf('Asia/Taipei'),'taiwan');assert.equal(countryOf('Europe/Berlin'),'');
});

test('the note waits a moment, downloads the map of this country and stays closed',async()=>{
  const node=(...children)=>({children,textContent:'',hidden:true});
  const go=node(),later=node(),box=node(node(),node(),node(go,later)),sent=[],opened=[];
  const make=zone=>createMapHelp({},{box,tr:t=>t,open:v=>opened.push(v),zone:()=>zone,json:async()=>({stage:'idle',installed:null}),post:async(...a)=>{sent.push(a);return {stage:'downloading',installed:null};}});
  const help=make('Asia/Taipei'),now={visible:true,reason:'tiles',parked:true};
  assert.equal(help.update(0,now),false);await Promise.resolve();await Promise.resolve();
  assert.equal(help.update(3500,now),true);assert.equal(go.hidden,false);
  await go.onclick();assert.deepEqual(sent,[['/api/navigation/offline',{country:'taiwan'}]]);
  help.update(3600,now);assert.equal(box.children[0].textContent,'正在下載離線地圖');
  later.onclick();assert.equal(help.update(9000,now),false);
  assert.equal(help.update(9100,{...now,reason:''}),false);
  const other=make('Europe/Berlin');other.update(0,now);await Promise.resolve();await Promise.resolve();other.update(3500,now);await go.onclick();
  assert.deepEqual(opened,['maps']);assert.equal(sent.length,1);
});

test('the map shows tyres only when one is low',()=>{
  const car={tpms:{fl:36,fr:36,rl:29,rr:36}},low=cardView('lowtyres',{car});
  assert.deepEqual(low.cells.map(c=>c.text),['左後','29']);assert.equal(low.warn,true);
  assert.equal(cardView('lowtyres',{car:{tpms:{fl:36,fr:36,rl:35,rr:36}}}),null);assert.equal(cardView('lowtyres',{}),null);
});
