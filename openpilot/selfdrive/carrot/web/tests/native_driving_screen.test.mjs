import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source=readFileSync(new URL('../js/pages/driving_screen.js',import.meta.url),'utf8');
const tick=()=>new Promise(setImmediate);
function viewer() {
  const events={}, docEvents={}, timers=new Map(), requests=[], released=[], status={};
  const surface={replaceChildren(image){ this.image=image; }};
  const doc={hidden:false,documentElement:{dataset:{page:'deviceVision'}},
    getElementById:id=>id==='nativeDrivingFrame'?surface:status, addEventListener:(n,f)=>docEvents[n]=f};
  let serial=0;
  const capability=[],window={addEventListener:(n,f)=>events[n]=f,dispatchEvent:event=>capability.push([event.type,event.detail])};
  const response=(status,id='10')=>({status,headers:{get:k=>k==='X-Frame-Id'?id:'1200'},blob:async()=>new Blob(['frame'])});
  vm.runInNewContext(source,{document:doc,window,CustomEvent,performance:{now:()=>5},AbortController,
    URL:{createObjectURL:()=>String(++serial),revokeObjectURL:u=>released.push(u)},
    Image:class{async decode(){}},setTimeout:(fn,ms)=>{timers.set(++serial,{fn,ms});return serial;},
    clearTimeout:id=>timers.delete(id),fetch:(url,opts)=>new Promise(resolve=>requests.push({url,opts,resolve}))});
  return {surface,status,requests,doc,docEvents,events,response,released,capability,fire(ms){
    const item=[...timers].find(([,t])=>t.ms===ms);assert.ok(item);timers.delete(item[0]);item[1].fn();}};
}

test('standalone web displays the device image on its current connection; duplicate frames still expire',async()=>{
  const v=viewer();const request=v.requests[0];
  assert.equal(request.url,'/api/driving-screen/frame');
  assert.equal(request.opts.headers['X-Carrot-View'],'driving');
  request.resolve(v.response(200));await tick();assert.ok(v.surface.image);
  v.fire(400);assert.equal(v.requests[1].opts.headers['X-Last-Frame'],'10');
  v.requests[1].resolve(v.response(304));await tick();v.fire(1200);
  assert.equal(v.surface.image,undefined);assert.equal(v.released.length,1);
});
test('hidden views discard late data and resuming automatically starts a new request',async()=>{
  const v=viewer();v.doc.hidden=true;v.docEvents.visibilitychange();
  assert.ok(v.requests[0].opts.signal.aborted);
  v.requests[0].resolve(v.response(200));await tick();assert.equal(v.surface.image,undefined);
  v.doc.hidden=false;v.docEvents.visibilitychange();v.requests[1].resolve(v.response(403));await tick();
  assert.match(v.status.textContent,/Carrot Vision/);
  assert.deepEqual(v.capability,[['carrot:devicescreenunavailable',403]]);
  v.doc.documentElement.dataset.page='tools';v.events['carrot:pagechange']();
  assert.equal(v.requests.length,2);
});
