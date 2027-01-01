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
test('only a computer that went quiet and came back is good, and its words are shown',async()=>{
  const p=page({unavailable:null,last:{running:false,reason:'quiet',said:['5003001901f4','6803']}});p.view.show(true);await p.view.read();
  assert.equal(p.root.hidden,false);assert.equal(p.nodes.result.dataset.good,'true');assert.equal(p.nodes.answers.textContent,'回答：5003001901f4 6803');
  for(const reason of ['refused','no_answer','goes_on','stays']){const q=page({unavailable:null,last:{running:false,reason,said:[]}});q.view.show(true);await q.view.read();assert.equal(q.nodes.result.dataset.good,'false');assert.equal(q.nodes.title.textContent,HOLD_WHY[reason]);}
});

test('it asks its own address and hides for other cars',async()=>{
  const p=page({unavailable:null,last:null},{running:true,phase:'ask',answers:{}});p.view.show(true);await p.view.read();
  await p.nodes.start.onclick();await new Promise(r=>setTimeout(r));
  assert.deepEqual(p.sent,[['/api/parking/hold-test',{action:'start'}]]);assert.equal(p.nodes.stop.hidden,false);
  const q=page({unavailable:'car',last:null});q.view.show(true);await q.view.read();assert.equal(q.root.hidden,true);
});

test('every reason of the device has words, in every language',()=>{
  const source=read('../../car/park_hold.py')+read('../../car/park_probe.py');
  const reasons=new Set([...source.matchAll(/, '([a-z_]+)'\),\n/g),...source.matchAll(/'(stopped|fault|stays|no_answer|parking|quiet|refused|goes_on|too_soon)'/g)].map(m=>m[1]));
  assert.ok(reasons.size>12);assert.deepEqual([...reasons].filter(r=>!(r in HOLD_WHY)),[]);
  const words=[...read('src/features/cab/park_steer.js').matchAll(/'([^'<>]*[\u4e00-\u9fff][^'<>]*)'/g)].map(m=>m[1]);
  assert.deepEqual(words.filter(w=>!KNOWN.has(w)),[]);
});
