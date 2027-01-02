import test from 'node:test';
import assert from 'node:assert/strict';
import {routeAhead,turnArrow} from '../src/features/cab/route.js';
import {countryOf,createMapHelp,mapHelp} from '../src/features/cab/map_help.js';
import {cardView} from '../src/features/cab/cards.js';
import {LANE,crossings,laneLines,laneRoads,laneShapes} from '../src/features/cab/map_lanes.js';
import {besideRoute,roadShift} from '../src/features/drive/contents/vision/hud/osm_world.js';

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

const plane=(a,b)=>[a,b],colors={main:[1,1,0],plain:[1,1,1],line:[.5,.5,.5],mainLine:[.6,.5,.2],centre:[.8,.6,0],taken:[0,0,1]};
test('lanes lie on the right half of a road for both directions, and our car in its own',()=>{
  const [one,two]=laneRoads([[3,true,true,[0,0,300,0]],[2,false,false,[0,100,300,100]],[9,true,true,[0,0,1,1]],[2,true,true,[5000,0,5100,0]],'x'],plane);
  const reach=shape=>{const e=[];for(let i=1;i<shape.points.length;i+=3)e.push(shape.points[i]);return [Math.min(...e),Math.max(...e)];};
  assert.deepEqual(reach(laneShapes([one],[],[],colors).ground).map(Math.round),[-1.5*LANE,1.5*LANE]);
  const both=reach(laneShapes([two],[],[],colors).ground);assert.ok(both[0]>99&&Math.round(both[1])===100+2*LANE,'north is up, the right is east');
  const line=laneLines([one,two],[3,3]);assert.equal(line.length,1);assert.ok(Math.abs(line[0].centre[1][1]-LANE)<1e-9);
  for(const [own,move] of [[1,LANE],[2,0],[3,-LANE]])assert.ok(Math.abs(roadShift(laneLines([one],[own,3]),150,0,0)-move)<1e-6,'the map moves, the car stays: lane '+own);
  assert.deepEqual(laneLines([one],[0,3]),[]);assert.deepEqual(laneLines([one],null),[]);assert.deepEqual(laneRoads(null,plane),[]);
});
test('no lines where another road crosses, and white ones on the route',()=>{
  const roads=laneRoads([[2,true,true,[0,0,300,0]]],plane),street=[{half:5,centre:[[150,-60],[150,-20],[150,20],[150,60]]}];
  const cross=crossings(street);assert.equal(cross([150,0],0),true);assert.equal(cross([130,0],0),false);assert.equal(cross([150,0],Math.PI/2),false,'the road itself');
  const free=laneShapes(roads,[],[],colors),cut=laneShapes(roads,street,[],colors);assert.ok(cut.ground.points.length<free.ground.points.length);assert.equal(free.over.points.length,0);
  const ours=laneShapes(roads,[],[[0,0],[300,0]],colors);assert.ok(ours.over.points.length>0);assert.deepEqual(ours.over.colors.slice(0,3),[0,0,1]);
});
