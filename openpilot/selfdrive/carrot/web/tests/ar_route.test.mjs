import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {arRoute,onRoute} from '../src/features/cab/ar_route.js';
import {arrowPlaces,drawArRoute} from '../src/features/drive/contents/vision/ar_arrows.js';

const near=(a,b,e)=>assert.ok(Math.abs(a-b)<=e,`${a} is not ${b}`);
const CORNER=[[0,0],[100,0],[100,200]]; // 100 m north, then to the east

test('the route begins under the car and bends where the map bends',()=>{
  const r=arRoute(CORNER,{north:40,east:6,heading:0},60); // GPS says 6 m beside the road
  assert.deepEqual([r.x[0],r.y[0]],[0,0]);near(r.x[20],40,.1);near(r.y[20],0,.1);
  const i=r.along.findIndex(s=>s>=100);near(r.x[i],60,.1);near(r.y[i],40,2);assert.equal(r.turn,60);
  assert.ok(r.along.at(-1)<=173);
  const left=arRoute([[0,0],[100,0],[100,-200]],{north:40,east:0,heading:0},60);assert.ok(left.y.at(-1)<-90);
});
test('a few degrees are the compass, more is the car turning',()=>{
  const slight=arRoute(CORNER,{north:10,east:0,heading:.05}),turning=arRoute(CORNER,{north:10,east:0,heading:.5});
  near(slight.y[30],0,.2);assert.ok(turning.y[30]<-20);
});
test('without turning a wrong compass does not turn the arrows aside',()=>{
  for(const heading of [-.4,-.2,.2,.4])near(arRoute(CORNER,{north:10,east:0,heading},null,false).y[30],0,.2);
  assert.equal(arRoute(CORNER,{north:10,east:0,heading:1},null,false),null);
  // Right after a corner the road here counts, not the one behind or ahead
  const after=arRoute(CORNER,{north:100,east:12,heading:Math.PI/2+.3},null,false);near(after.y[30],0,.2);assert.ok(after.x[30]>55);
});
test('no arrows away from the route or against it',()=>{
  assert.equal(arRoute(CORNER,{north:40,east:60,heading:0}),null);
  assert.equal(onRoute([[0,0],[100,0]],{north:50,east:0,heading:Math.PI}),null);
  assert.equal(arRoute(CORNER,null),null);assert.equal(arRoute([[0,0]],{north:0,east:0,heading:0}),null);
  assert.equal(arRoute(CORNER,{north:40,east:0,heading:0},900).turn,null);
});
test('close to the car the planned path decides, far away the map',()=>{
  const r=arRoute(CORNER,{north:0,east:0,heading:0}),places=arrowPlaces(r,()=>1.5);
  near(places[0].y,1.5,.01);near(places.find(p=>p.s>70).y,0,.1);
  const last=places.at(-1);near(last.angle,Math.PI/2,.05);assert.ok(last.y>15);
  near(arrowPlaces(r,()=>40)[0].y,0,.01); // a path that far off is another road
});
test('arrows and the sign are drawn in front of the camera only',()=>{
  const drawn=[],geometry={drawPolygon:(p,fill)=>drawn.push([p,fill]),projectPoint:(_t,x,y,z)=>({x:640+900*y/x,y:360+900*z/x}),
    samplePathY:()=>0,samplePathZ:()=>1.2,circlePolygon:(x,y,r)=>[{x:x-r,y},{x,y:y-r},{x:x+r,y}]};
  const route={...arRoute(CORNER,{north:40,east:0,heading:0},60),side:'right'};
  assert.equal(drawArRoute(geometry,null,route,{},0,720),true);
  assert.ok(drawn.length>10);for(const [p] of drawn)for(const q of p)assert.ok(Number.isFinite(q.x)&&Number.isFinite(q.y));
  const n=drawn.length;drawn.length=0;drawArRoute(geometry,null,{...route,turn:null},{},0,720);assert.equal(drawn.length,n-3);
  assert.equal(drawArRoute(geometry,null,null,{},0,720),false);assert.equal(drawArRoute({},null,route,{},0,720),false);
});
test('nothing asks for a key or another map service any more',()=>{
  for(const file of ['navigation.html','index.html','js/pages/navigation_map.js','js/pages/navigation_zh_tw.js','js/translations/zh-tw.js','js/translations/en.js'])
    assert.doesNotMatch(readFileSync(new URL('../'+file,import.meta.url),'utf8'),/mapbox/i,file);
  const page=readFileSync(new URL('../navigation.html',import.meta.url),'utf8');for(const id of ['navData','navDataText','navDataButton'])assert.ok(page.includes(`id="${id}"`));
});
