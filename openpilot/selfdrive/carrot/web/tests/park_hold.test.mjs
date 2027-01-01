import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createParkHoldTest,HOLD_WHY} from '../src/features/cab/park_steer.js';
import {KNOWN} from '../src/features/cab/i18n.js';

const read=path=>readFileSync(new URL('../'+path,import.meta.url),'utf8');
function page(value,last){
  const nodes={},root={hidden:true,querySelector:s=>nodes[s.slice(11,-1)]??={hidden:false,disabled:false,dataset:{},textContent:''}},sent=[];
  return {nodes,root,sent,view:createParkHoldTest(root,{json:async()=>value,post:async(...a)=>{sent.push(a);return {last};},every:()=>{}})};
}
const ALL={steering:.1,brake:.05,brake_hold:.05,f5:.03,60:.03,'2b5':.13};

test('it is good only when everything answered and went back',async()=>{
  const p=page({unavailable:null,last:{running:false,reason:'done',ahead:8,answers:ALL}});p.view.show(true);await p.view.read();
  assert.equal(p.root.hidden,false);assert.equal(p.nodes.result.dataset.good,'true');assert.equal(p.nodes.answers.textContent,'有回應 6/6');
  const q=page({unavailable:null,last:{running:false,reason:'done',ahead:0,answers:{...ALL,brake:null}}});q.view.show(true);await q.view.read();
  assert.equal(q.nodes.result.dataset.good,'false');assert.equal(q.nodes.title.textContent,'只有一部分回應');assert.match(q.nodes.answers.textContent,/5\/6.*煞車$/);
  const r=page({unavailable:null,last:{running:false,reason:'stays',answers:ALL}});r.view.show(true);await r.view.read();assert.equal(r.nodes.result.dataset.good,'false');
});

test('it asks its own address and hides for other cars',async()=>{
  const p=page({unavailable:null,last:null},{running:true,phase:'ask',answers:{}});p.view.show(true);await p.view.read();
  await p.nodes.start.onclick();await new Promise(r=>setTimeout(r));
  assert.deepEqual(p.sent,[['/api/parking/hold-test',{action:'start'}]]);assert.equal(p.nodes.stop.hidden,false);
  const q=page({unavailable:'car',last:null});q.view.show(true);await q.view.read();assert.equal(q.root.hidden,true);
});

test('every reason of the device has words, in every language',()=>{
  const source=read('../../car/park_hold.py')+read('../../car/park_probe.py');
  const reasons=new Set([...source.matchAll(/, '([a-z_]+)'\),\n/g),...source.matchAll(/'(stopped|fault|stays|no_answer|done|parking|breaks)'/g)].map(m=>m[1]));
  assert.ok(reasons.size>12);assert.deepEqual([...reasons].filter(r=>!(r in HOLD_WHY)),[]);
  const words=[...read('src/features/cab/park_steer.js').matchAll(/'([^'<>]*[\u4e00-\u9fff][^'<>]*)'/g)].map(m=>m[1]);
  assert.deepEqual(words.filter(w=>!KNOWN.has(w)),[]);
});
