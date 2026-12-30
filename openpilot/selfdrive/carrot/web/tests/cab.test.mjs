import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {cabLayout} from '../src/features/cab/layout.js';
import {deviceAlert,duckedVolume} from '../src/features/cab/alerts.js';
import {distanceText,routeAhead,routeCoordinates,tripSummary,turnKind,TURN_WORDS} from '../src/features/cab/route.js';
import {createCabPreferences} from '../src/features/cab/preferences.js';
import {AWAY,createDeviceLink} from '../src/features/cab/device_link.js';
import {createFramePoller} from '../src/features/cab/frames.js';
import {createLiveCamera,liveCluster} from '../src/features/cab/live.js';
import {vehicleView} from '../src/features/cab/vehicles.js';
import {createMapHome,mapCamera,mapColors} from '../src/features/cab/map_home.js';
import {WorldPose} from '../src/features/drive/contents/vision/hud/osm_world.js';

const near=(a,b,e)=>assert.ok(Math.abs(a-b)<=e,`${a} is not ${b}`);
const html=readFileSync(new URL('../cab.html',import.meta.url),'utf8'),entry=readFileSync(new URL('../src/entries/cab.js',import.meta.url),'utf8');

test('the bottom row fits phones, tablets and car screens, with large text and a margin',()=>{
  for(const [w,h] of [[1920,720],[1280,480],[960,360],[1920,1080],[1280,800],[1024,600],[844,390],[740,360],[800,480],[1024,768],[412,892],[360,640],[768,1024]])
    for(const text of [90,100,140])for(const edge of [0,7]){
      const l=cabLayout(w,h,{text,edge}),room=w-2*l.insetX;
      assert.ok(l.unit>=.4&&l.unit<=2,`${w}x${h} ${l.unit}`);
      // Entries 5 x 128 with their gaps, the speed at the left and the trip at the right
      const need=l.mode==='wide'?(680+250+260+100)*l.unit:(l.portrait?500:900)*l.unit;
      assert.ok(need<=room*1.12,`${w}x${h} at ${text}% needs ${need} of ${room}`);
      assert.equal(l.portrait,h-2*l.insetY>w-2*l.insetX);
    }
  assert.equal(cabLayout(1920,720).mode,'wide');assert.equal(cabLayout(1024,768).mode,'tall');
});

test('warnings of the device: takeover covers the screen, music gets quiet at once and returns slowly',()=>{
  assert.equal(deviceAlert(null),null);
  assert.equal(deviceAlert({alertSize:'none',alertText1:'x'}),null);
  assert.deepEqual(deviceAlert({alertSize:'full',alertStatus:'critical',alertText1:'立即接手方向盤',alertText2:'系統無法繼續控制'}),{level:3,title:'立即接手方向盤',detail:'系統無法繼續控制'});
  const attention=deviceAlert({alertSize:'mid',alertStatus:'userPrompt',alertText1:'',alertText2:'請注視前方'});
  assert.deepEqual(attention,{level:2,title:'請注視前方',detail:''});
  let volume=duckedVolume(1,attention,.1);
  assert.ok(volume<.2);
  volume=duckedVolume(volume,null,.1);assert.ok(volume<.3);
  for(let i=0;i<40;i++)volume=duckedVolume(volume,null,.1);
  assert.equal(volume,1);
});

test('the route starts beside the car, ends in reach and ignores a far one',()=>{
  const line=[[0,0],[1000,0],[1000,3000]],part=routeAhead(line,[500,6]);
  near(part[0][0],455,.1);near(part[1][0],500,.1);
  assert.deepEqual(part[2],[1000,0]);
  assert.deepEqual(routeAhead(line,[500,900]),[]);
  assert.deepEqual(routeAhead(line,null),[]);
  assert.equal(routeCoordinates({coordinates:[[121.5,25],[null,1],'x',[121.6,25.1]]}).length,2);
});

test('instructions and the trip are told in a few words',()=>{
  assert.equal(turnKind({modifier:'right',type:'turn'}),'right');
  assert.equal(turnKind({modifier:'right',type:'off ramp'}),'slight-right');
  assert.equal(turnKind({modifier:'sharp left',type:'turn'}),'sharp-left');
  assert.equal(turnKind({type:'arrive',modifier:'left'}),'end');
  for(const kind of ['right','slight-right','sharp-left','end','round','uturn','straight'])assert.ok(TURN_WORDS[kind],kind);
  assert.equal(distanceText(187),'190 m');assert.equal(distanceText(1240),'1.2 公里');
  assert.deepEqual(tripSummary({remaining_s:3900,remaining_m:42000},new Date(2026,11,24,23,10)),{arrival:'00:15',time:'1 時 5 分',distance:'42 公里'});
  assert.equal(tripSummary(null),null);
});

test('choices are checked and stay on this screen',()=>{
  const store=new Map([['carrot_cab','{"text":"140","edge":"99","appearance":"dark"}']]);
  const target={localStorage:{getItem:k=>store.get(k)??null,setItem:(k,v)=>store.set(k,v)}},prefs=createCabPreferences(target);
  assert.deepEqual([prefs.get('text'),prefs.get('edge'),prefs.get('appearance'),prefs.get('alerts')],['140','0','dark','on']);
  assert.equal(prefs.set('edge','3'),false);assert.equal(prefs.set('edge','4'),true);
  assert.equal(createCabPreferences(target).get('edge'),'4');
  assert.equal(createCabPreferences({get localStorage(){throw Error();}}).get('text'),'100');
});

function linkFixture(){
  let at=0,next=0;const sockets=[],timers=new Map(),accepted=[];
  const target={location:{protocol:'http:',host:'car:7000'},performance:{now:()=>at},setTimeout:(f,ms)=>{timers.set(++next,{f,at:at+ms});return next;},clearTimeout:id=>timers.delete(id),
    WebSocket:class{constructor(url){this.url=url;this.readyState=1;this.sent=[];sockets.push(this);}send(text){this.sent.push(text);}close(){this.closed=true;this.readyState=3;}},
    CarrotCompactConnection:{watch:()=>({received(){},stop(){}})},CarrotVisionCompact:{decodeFrames:()=>[{service:'carState'}]}};
  const link=createDeviceLink(target,{accept:f=>accepted.push(f),get:s=>s==='deviceState'?{deviceType:'mici'}:null},['carState']);
  const run=ms=>{const end=at+ms;for(;;){const due=[...timers].filter(([,t])=>t.at<=end).sort((a,b)=>a[1].at-b[1].at)[0];if(!due)break;timers.delete(due[0]);at=due[1].at;due[1].f();}at=end;};
  return {link,sockets,accepted,run,data:(i=sockets.length-1)=>sockets[i].onmessage({data:new ArrayBuffer(8)}),now:()=>at};
}
test('the connection opens again by itself',()=>{
  const {link,sockets,accepted,run,data,now}=linkFixture();
  assert.equal(link.status(0).state,'wait');
  link.resume();assert.equal(sockets.length,1);assert.match(sockets[0].url,/^ws:\/\/car:7000\/ws\/compact_state\?services=carState$/);
  run(100);sockets[0].onmessage({data:'{"mode":"carrot-state-v1"}'});data();
  assert.equal(accepted.length,1);assert.deepEqual(link.status(200),{state:'ok',text:'C4 已連線'});
  assert.equal(link.status(2000).state,'lost');
  sockets[0].onclose();assert.ok(sockets[0].closed);run(1000);assert.equal(sockets.length,2);assert.ok(now()>1000);
  link.pause(true);assert.ok(sockets[1].closed);run(60000);assert.equal(sockets.length,2);
});

test('the surround view of the car does not end the connection, a page that stays away does',()=>{
  const {link,sockets,run,data,now}=linkFixture();
  link.resume();data();link.pause();link.pause();
  for(let i=0;i<60;i++){run(1000);data();}
  link.resume();assert.equal(sockets.length,1);assert.equal(sockets[0].closed,undefined);assert.equal(link.status(now()).state,'ok');
  run(200);data();run(170000);assert.equal(sockets[0].closed,undefined,'the return ended the wait');
  link.pause();run(AWAY+1);assert.ok(sockets[0].closed);assert.equal(sockets.length,1);
  link.resume();assert.equal(sockets.length,2);
});

test('after Android stopped the page a dead connection is replaced at once and without a message',()=>{
  const {link,sockets,run,data,now}=linkFixture();
  link.resume();data();link.pause();run(40000);
  link.resume();assert.equal(sockets[0].sent.length,1);assert.equal(link.status(now()).state,'ok');
  run(2000);assert.equal(sockets.length,2);data();run(1000);assert.equal(link.status(now()).state,'ok');
  link.pause();sockets[1].readyState=3;link.resume();assert.equal(sockets.length,3);
  run(3000);assert.equal(link.status(now()).state,'lost','a device that is off is still told');
});

test('pictures are only asked for while they are looked at',async()=>{
  const calls=[],timers=[];let status=200;
  const target={AbortController,setTimeout:(f,ms)=>{timers.push([f,ms]);return timers.length;},clearTimeout(){},URL:{createObjectURL:()=>'blob:x',revokeObjectURL(){}},
    fetch:async(url,options)=>{calls.push([url,options.headers]);return {status,headers:{get:()=>'7'},blob:async()=>({})};}};
  const image={hidden:true,removeAttribute(){delete this.src;}},notice={textContent:''},frames=createFramePoller(target,{image,notice});
  assert.equal(calls.length,0);
  frames.start('device');await new Promise(r=>setImmediate(r));
  assert.equal(calls[0][0],'/api/driving-screen/frame');assert.equal(calls[0][1]['X-Carrot-View'],'driving');assert.equal(image.hidden,false);
  status=204;timers.at(-1)[0]();await new Promise(r=>setImmediate(r));
  assert.equal(calls[1][1]['X-Last-Frame'],'7');assert.equal(image.hidden,true);assert.match(notice.textContent,/行駛/);
  frames.stop();const count=calls.length;timers.at(-1)[0]();await new Promise(r=>setImmediate(r));assert.equal(calls.length,count);
});

test('without a position the map goes on with our own speed, and stops without that',()=>{
  const pose=new WorldPose();pose.keep=true;
  pose.accept({lat:25,lon:121,heading:0,speed:10,yawRate:0,age:0},0);pose.step(0);
  for(let t=50;t<=2500;t+=50)pose.step(t);
  pose.accept(null,2500);
  let view;for(let t=2550;t<=12500;t+=50)view=pose.step(t,{speed:20,yaw:0});
  near(view.north,25+20*10,8);assert.notEqual(pose.lost,null);
  pose.accept({lat:25+240/111319.49,lon:121,heading:0,speed:20,yawRate:0,age:0},12500);pose.step(12550);
  assert.equal(pose.lost,null);
  const other=new WorldPose();other.accept({lat:25,lon:121,heading:0,speed:10,yawRate:0,age:0},0);other.step(0);
  assert.equal(other.step(9000),null,'the 3D view of the drive page still hides an old map');
});

test('the camera shows more at speed and the map does not start without WebGL',()=>{
  const slow=mapCamera(1280,480,{speed:5}),fast=mapCamera(1280,480,{speed:30});
  assert.ok(fast.range>slow.range*1.4&&slow.position[2]>50&&slow.position[0]<0);
  assert.ok(mapCamera(1280,480,{zoom:9}).range>=slow.range/2.7);
  assert.notDeepEqual(mapColors(true).road,mapColors(false).road);
  const node=()=>({className:'',children:[],append(...n){this.children.push(...n);},setAttribute(){}});
  const map=createMapHome({createElement:node},{fetch:async()=>{throw Error();},performance:{now:()=>0}},{rendererFactory(){throw Error('no WebGL');}});
  assert.equal(map.render(0,{width:100,height:100}),false);
  map.zoomBy(100);assert.equal(map.moved,true);map.recentre();assert.equal(map.moved,false);map.dispose();
});

test('the page has every part its script uses, all entries, and what the Android app expects',()=>{
  const ids=new Set([...html.matchAll(/ id="([^"]+)"/g)].map(m=>m[1]));
  for(const [,id] of entry.matchAll(/\$\('([A-Za-z]+)'\)/g))assert.ok(ids.has(id),id);
  assert.deepEqual([...html.matchAll(/data-open="([a-z]+)"/g)].map(m=>m[1]),['map','scene','camera','music','trips','car','signal','settings']);
  assert.match(entry,/window\.CarrotCockpit=\{layoutVersion:(2[2-9]|[3-9]\d),pause,/);
  assert.match(entry,/back\(\)/);assert.match(entry,/updateAllowed:/);
  // The old pages are only loaded when they are opened
  assert.doesNotMatch(html,/<iframe/);
  assert.match(html,/viewport-fit=cover/);
});

test('the vehicle sheet names the car in use, offers what is possible and never while driving',()=>{
  const car=(id,extra={})=>({id,name:'Car '+id,platform:'KIA_EV6',new:false,used:id==='b'?9e8:0,...extra});
  const value={auto:true,active:'a',limit:12,offroad:true,manage:true,present:{platform:'TOYOTA_RAV4_TSS2',saved:false},vehicles:[car('c'),car('b'),car('a')]};
  const v=vehicleView(value);
  assert.deepEqual(v.rows.map(r=>r.id),['a','b','c']);assert.equal(v.label,'Car a');assert.equal(v.save,'TOYOTA RAV4 TSS2');assert.equal(v.locked,false);assert.equal(v.attention,false);
  const inP=vehicleView({...value,offroad:false});assert.equal(inP.locked,false);assert.equal(inP.loadLocked,true);assert.match(inP.note,/套用.*熄火/);
  const driving=vehicleView({...value,offroad:false,manage:false});assert.equal(driving.locked,true);assert.equal(driving.loadLocked,true);assert.match(driving.note,/P 檔/);
  assert.equal(vehicleView({...value,active:'c',vehicles:[car('c',{new:true})]}).attention,true);
  assert.equal(vehicleView({...value,limit:3}).save,null);
  const empty=vehicleView({...value,active:null,vehicles:[],present:null});assert.equal(empty.label,'');assert.match(empty.note,/發動/);
  assert.equal(vehicleView(null).locked,true);
});

test('the live picture opens the drive page once, waits for permission, starts again after a refusal and ends with the panel',async()=>{
  const calls=[],states=[],data={},timers=[];let clock=0,allowed=false,removed=0;
  const style=()=>({}),w={showPage:p=>calls.push(p),dispatchEvent(){},Event:class{},CarrotVisionState:{active:false,environment:{carrotVisionEnabled:0}},
    document:{documentElement:{hasAttribute:()=>true},body:{dataset:data},head:{append(){}},createElement:style},
    CarrotVisionSyncAvailability:async()=>allowed,CarrotVisionStart:async o=>{calls.push(o);w.CarrotVisionState.active=true;},CarrotVisionStop:async()=>{calls.push('stop');w.CarrotVisionState.active=false;}};
  const doc={createElement:()=>({style:{},contentWindow:w,remove(){removed++;}})},host={prepend(){}};
  const target={performance:{now:()=>clock},setTimeout:f=>timers.push(f),clearTimeout(){}};
  const live=createLiveCamera(doc,target,host,s=>states.push(s)),step=async()=>{clock+=3000;await timers.at(-1)();};
  live.start();live.start();assert.deepEqual(states,['wait']);
  await step();assert.equal(states.at(-1),'off');assert.equal(calls.filter(c=>c==='carrot').length,1);
  assert.equal(data.cockpitLive,'true');assert.equal(data.cockpitFraming,'crop');
  allowed=true;live.retry();await step();assert.deepEqual(calls.at(-1),{cockpitLive:true});
  w.CarrotVisionState.controlState='live';await step();assert.equal(states.at(-1),'live');
  w.CarrotVisionState.controlState='blocked';await step();assert.equal(states.at(-1),'busy');
  for(let i=0;i<5;i++)await step();assert.ok(calls.includes('stop'));
  await step();const n=timers.length;live.stop();assert.equal(removed,1);assert.equal(live.state,'');
  await timers.at(-1)();assert.equal(timers.length,n,'nothing goes on after the panel was closed');
});

test('the instrument of the live picture tells what is controlled and never claims it without a report',()=>{
  assert.deepEqual(liveCluster(70,{latActive:true,longActive:false}),{part:50,active:true,text:'轉向控制中'});
  assert.equal(liveCluster(300,{latActive:true,longActive:true}).part,100);
  assert.equal(liveCluster(50,{latActive:true,longActive:true}).text,'轉向與車速控制中');
  assert.deepEqual(liveCluster(null,null),{part:0,active:false,text:''});
  assert.deepEqual(liveCluster(0,{latActive:false,longActive:false}),{part:0,active:false,text:'未啟用'});
});
