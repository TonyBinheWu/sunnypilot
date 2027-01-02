import assert from 'node:assert/strict';
import test from 'node:test';
import {SteadyShift,routeRoads,WorldPose,buildWorld,createOsmWorld,surePose,decodeTile,outdoorColors,outerLanes,roadHalfWidth,roadShift,roadStrip,tilePosition,worldPalette} from '../src/features/drive/contents/vision/hud/osm_world.js';

const HOME=[25.0375,121.5637],near=(a,b,e=.05)=>assert.ok(Math.abs(a-b)<=e,`${a} is not ${b}`);
const palette=worldPalette({path:'#465b72',lane:'#ffffff',...outdoorColors(false)},false);
const metres=(north,east)=>{const [x,y]=tilePosition(HOME[0]+north/111319.49,HOME[1]+east/(111319.49*Math.cos(HOME[0]*Math.PI/180)));return [x,y];};
const box=ring=>{const x=[...ring].filter((_,i)=>!(i%2)),y=[...ring].filter((_,i)=>i%2);return [Math.min(...x),Math.min(...y),Math.max(...x),Math.max(...y)];};
const road=(points,extra={})=>{const line=Float64Array.from(points.flatMap(p=>metres(...p)));return {line,box:box(line),half:5,rail:false,order:5,...extra};};

// A small vector tile writer, enough for one layer.
const varint=n=>{const out=[];do{out.push((n&127)|(n>127?128:0));n=Math.floor(n/128);}while(n);return out;};
const field=(id,data)=>[id<<3|2,...varint(data.length),...data];
const text=s=>[...Buffer.from(s)],zig=n=>n<0?-2*n-1:2*n;
function layer(name,features,keys,values){
  const body=[...field(1,text(name)),120,2,40,...varint(4096)];
  for(const {type,tags,geometry} of features)body.push(...field(2,[...field(2,tags.flatMap(varint)),24,type,...field(4,geometry.flatMap(varint))]));
  for(const key of keys)body.push(...field(3,text(key)));
  for(const value of values)body.push(...field(4,typeof value==='boolean'?[56,value?1:0]:field(1,text(value))));
  return field(3,body);
}

test('decodes roads and buildings, and leaves out tunnels and footways',()=>{
  const line=[9,zig(100),zig(200),10,zig(50),zig(0)],square=[9,zig(0),zig(0),26,zig(40),zig(0),zig(0),zig(40),zig(-40),zig(0),15];
  const bytes=Uint8Array.from([
    ...layer('streets',[{type:2,tags:[0,0],geometry:line},{type:2,tags:[0,0,1,2],geometry:line},{type:2,tags:[0,1],geometry:line}],['kind','tunnel'],['primary','footway',true]),
    ...layer('buildings',[{type:3,tags:[],geometry:square}],[],[]),
  ]);
  const tile=decodeTile(bytes,10,20);
  assert.equal(tile.roads.length,1);
  near(tile.roads[0].line[0],10+100/4096,1e-9);near(tile.roads[0].line[1],20+200/4096,1e-9);
  assert.equal(tile.buildings.length,1);assert.equal(tile.buildings[0].rings[0].length,8);
});

test('road width follows the class, the direction and slip roads',()=>{
  assert.ok(roadHalfWidth({kind:'motorway'})>roadHalfWidth({kind:'residential'}));
  assert.ok(roadHalfWidth({kind:'primary',oneway:true})<roadHalfWidth({kind:'primary'}));
  assert.ok(roadHalfWidth({kind:'motorway',link:true})<roadHalfWidth({kind:'motorway',oneway:true}));
  assert.equal(roadHalfWidth({kind:'footway'}),0);
});

test('a road strip keeps its width in a bend and survives repeated points',()=>{
  const {centre,side}=roadStrip([[0,0],[0,0],[40,0],[40,40]],5);
  assert.equal(centre.length,side.length);
  for(const n of side)assert.ok(Math.hypot(...n)<=1/.6+1e-6&&Math.hypot(...n)>=.99);
  assert.equal(roadStrip([[1,1],[1,1]],5),null);
});

test('geometry is in metres north and east, and only near the car',()=>{
  const ring=Float64Array.from([[20,20],[20,30],[30,30],[30,20]].flatMap(p=>metres(...p))),[x0,,x1]=box(ring);
  const tile={roads:[road([[-50,0],[50,0]]),road([[2000,0],[2100,0]])],areas:[],buildings:[{rings:[ring],box:box(ring),size:(x1-x0)**2}]};
  const world=buildWorld([tile],...HOME,palette);
  assert.equal(world.lines.length,1);
  const east=[...world.flat].filter((_,i)=>i%3===1);
  near(Math.max(...east),5.38,.1);near(Math.min(...east),-5.38,.1);
  const height=Math.max(...[...world.solid].filter((_,i)=>i%3===2));
  assert.ok(height>=3&&height<=16);
  assert.equal(world.solid.length,world.normals.length);assert.equal(world.solid.length,world.solidColors.length);
  assert.equal(buildWorld([tile,tile],...HOME,palette).solid.length,world.solid.length,'the same building in two tiles is drawn once');
  assert.deepEqual([...buildWorld([tile],...HOME,palette).solid],[...world.solid],'a building keeps its height');
});

test('the map moves sideways just enough to put the car on its road',()=>{
  const lines=[{centre:[[-50,0],[50,0]],half:5}];
  assert.equal(roadShift(lines,0,0,0),0);
  near(roadShift(lines,0,8,0),8-3.67); // the car is 8 m east of the road, so the map moves right
  near(roadShift(lines,0,-8,0),-(8-3.67));
  assert.equal(roadShift(lines,0,8,Math.PI/2),0,'a crossing road is not the car\'s road');
  assert.equal(roadShift(lines,0,40,0),0,'too far to be the same road');
  near(roadShift([{centre:[[-50,0],[50,0]],half:5}],0,0,0,[-1.6,4.8]),0);
  assert.ok(roadShift(lines,0,2,0,[-1.6,4.8])>1.5,'the lane lines have to lie on the road too');
});

test('lane lines are used only when at least two are certain',()=>{
  const line=y=>({x:[0,10,50],y:[y,y,y]});
  assert.deepEqual(outerLanes({laneLines:[line(-5),line(-1.6),line(1.6),line(5)],laneLineProbs:[.1,.9,.9,.6]}),[-1.6,5]);
  assert.equal(outerLanes({laneLines:[line(-1.6)],laneLineProbs:[.9]}),null);
  assert.equal(outerLanes(null),null);
});

test('the position runs on between fixes, eases onto new ones, and ends with the data',()=>{
  const pose=new WorldPose(),fix=(more={})=>({lat:HOME[0],lon:HOME[1],heading:0,speed:10,yawRate:0,age:0,...more});
  pose.accept(fix(),1000);
  near(pose.step(1000).north,0);
  for(let t=1033;t<=2000;t+=33)pose.step(t);
  near(pose.view.north,10,.6);near(pose.view.east,0);
  pose.accept(fix({lat:HOME[0]+13/111319.49}),2000);
  const before=pose.view.north,after=pose.step(2033).north;
  assert.ok(after-before<1,'no jump');
  for(let t=2066;t<3500;t+=33)pose.step(t);
  near(pose.view.north,13+14.6,.8);
  assert.equal(pose.step(6000),null,'an old fix is not trusted');
  pose.accept(null,6000);assert.equal(pose.step(6001),null);
  pose.accept(fix({lat:NaN}),6100);assert.equal(pose.step(6101),null);
});

test('the turn rate turns the map before the next fix does',()=>{
  const pose=new WorldPose();
  pose.accept({lat:HOME[0],lon:HOME[1],heading:0,speed:10,yawRate:.3,age:0},0);pose.step(0);
  const first=pose.step(100).heading;
  assert.ok(first>.015&&first<.031);
});

test('without a position nothing is shown, and a stopped scene asks for nothing',async()=>{
  const calls=[],target={performance:{now:()=>0},fetch:async url=>{calls.push(url);return {ok:true,json:async()=>({ok:true,pose:null})};}};
  const world=createOsmWorld(target),input={palette:{path:'#465b72',lane:'#fff',...outdoorColors(true)},night:true};
  assert.equal(world.update(0,input),false);
  await new Promise(r=>setTimeout(r,5));
  assert.equal(world.update(100,input),false);
  assert.deepEqual(calls,['/api/navigation/scene'],'one request until the next is due, and no tiles');
  world.dispose();world.update(99999,input);
  assert.equal(calls.length,1);
});

test('one lost answer is asked again at once, and a place the device estimates is told apart',async()=>{
  let clock=0,fail=true,calls=0;
  const target={performance:{now:()=>clock},fetch:async url=>{
    if(!url.endsWith('/scene'))return {ok:false};
    calls++;if(fail)throw Error('radio');
    return {ok:true,json:async()=>({pose:{lat:25,lon:121,heading:0,speed:10,yawRate:0,age:0,estimated:true}})};
  }};
  const world=createOsmWorld(target),palette={sky:'#000000',verge:'#101010',edge:'#202020',road:'#303030'};
  const ask=async()=>{world.update(clock,{palette});await new Promise(r=>setImmediate(r));};
  await ask();assert.equal(calls,1);
  clock=600;await ask();assert.equal(calls,1);
  clock=800;fail=false;await ask();assert.equal(calls,2);
  world.update(clock+=50,{palette});assert.equal(world.coasting,true);
  world.dispose();
  const silent=createOsmWorld(target);fail=true;calls=0;clock=0;
  for(;clock<20000;clock+=100){silent.update(clock,{palette});await new Promise(r=>setImmediate(r));}
  assert.ok(calls<=8,'and without the device it is asked seldom');silent.dispose();
});

test('the parked place is only for the map, the view of the road waits for a sure one',async()=>{
  let pose={lat:25,lon:121,heading:1,speed:0,yawRate:0,age:0,estimated:true,remembered:true},clock=0;
  const target={performance:{now:()=>clock},fetch:async url=>url.endsWith('/scene')?{ok:true,json:async()=>({pose})}:{ok:false}};
  const palette={sky:'#000000',verge:'#101010',edge:'#202020',road:'#303030'},map=createOsmWorld(target,{rough:true}),view=createOsmWorld(target);
  const look=async()=>{for(const w of [map,view]){w.update(clock,{palette});await new Promise(r=>setImmediate(r));}clock+=50;for(const w of [map,view])w.update(clock,{palette});clock+=2000;};
  await look();assert.equal(map.rough,'remembered');assert.equal(view.rough,'');assert.equal(view.coasting,false);assert.equal(map.coasting,true);
  pose={lat:25,lon:121,heading:0,speed:0,yawRate:0,age:0,estimated:false,direction:false};await look();assert.equal(map.rough,'direction');
  pose={lat:25,lon:121,heading:0,speed:0,yawRate:0,age:0,estimated:false};await look();assert.equal(map.rough,'');
  assert.equal(surePose(pose),pose);assert.equal(surePose({...pose,direction:false}),null);assert.equal(surePose(null),null);
  map.dispose();view.dispose();
});

test('of two roads side by side the one of the route is ours, and the map does not jump between them',()=>{
  const line=east=>({centre:[-60,-30,0,30,60].map(n=>[n,east]),half:4}),cross={centre:[-60,-30,0,30,60].map(e=>[0,e]),half:4},lines=[line(0),line(16),cross];
  assert.deepEqual(routeRoads(lines,[[-100,16],[100,16]]),[lines[1]]);assert.deepEqual(routeRoads(lines,null),[]);
  assert.ok(roadShift(lines,0,5,0)>2);assert.ok(roadShift([lines[1]],0,5,0,null,null)<-8);assert.equal(roadShift([],0,5,0,null,null),null);
  const steady=new SteadyShift();assert.equal(steady.update(5,0),5);assert.equal(steady.update(-3,100),5);assert.equal(steady.update(5.5,900),5.5);
  assert.equal(steady.update(-3,1000),5.5);assert.equal(steady.update(-3,2400),5.5);assert.equal(steady.update(-3,2600),-3);
});

test('the car is never put on the other side of the road',()=>{
  const line=(east,way,half=5)=>({centre:[[-60,east],[0,east],[60,east]],half,way});
  // We drive north, one carriageway each way: theirs is nearer
  const both=[line(-6,-1),line(8,1)];
  assert.ok(roadShift(both,0,0,0)<-4,'onto ours on the right');assert.ok(roadShift(both,0,2,Math.PI)<-4,'on the way back it is on our right as well');
  assert.equal(roadShift([line(0,-1)],0,0,0),0,'a road against us is no road for us');
  // One road for both directions: the right half
  assert.ok(Math.abs(roadShift([line(0,0)],0,-2,0)+3.5)<1e-9);assert.equal(roadShift([line(0,0)],0,2,0),0);assert.ok(Math.abs(roadShift([line(0,0)],0,2,Math.PI)+3.5)<1e-9);
  assert.ok(Math.abs(roadShift([line(0,0,3)],0,-1,0)+1)<1e-9,'a narrow one is driven in the middle');
});
