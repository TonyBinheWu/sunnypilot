import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createParkSteerTest,testWords,WHY} from '../src/features/cab/park_steer.js';
import {KNOWN} from '../src/features/cab/i18n.js';

const read=path=>readFileSync(new URL('../'+path,import.meta.url),'utf8');
function page(answer,asked={}){
  const nodes={},root={hidden:true,querySelector:s=>nodes[s.slice(12,-1)]??={hidden:false,disabled:false,dataset:{},textContent:''}},sent=[];let tick;
  const view=createParkSteerTest(root,{json:async()=>answer.value,post:async(url,body)=>{sent.push([url,body]);if(asked.error)throw Error(asked.error);return {last:asked.last};},every:f=>{tick=f;}});
  return {nodes,root,sent,view,tick:()=>tick()};
}

test('the result says whether both sides were reached',()=>{
  assert.equal(testWords({running:false,reason:'done',left:20,right:19.6,gear:'reverse'}).good,true);
  assert.equal(testWords({running:false,reason:'done',left:3,right:19,gear:'drive'}).good,false);
  assert.deepEqual(testWords({running:false,reason:'brake',left:5,right:0,gear:'drive'}),{title:'煞車要一直踩住',good:false,gear:'D'});
  assert.equal(testWords({running:true,phase:'steer',step:1}).title,'往右 20 度');assert.equal(testWords(null).title,'');
});

test('only the EV6 sees it, and it starts only when everything is set',async()=>{
  const answer={value:{unavailable:'car',last:null}},p=page(answer,{last:{running:true,phase:'ask',step:0}});
  p.view.show(true);await p.view.read();assert.equal(p.root.hidden,true);
  answer.value={unavailable:'restart',last:null};await p.view.read();
  assert.equal(p.root.hidden,false);assert.equal(p.nodes.start.disabled,true);assert.equal(p.nodes.note.textContent,WHY.restart);
  answer.value={unavailable:null,last:null};await p.view.read();assert.equal(p.nodes.start.disabled,false);
  await p.nodes.start.onclick();await new Promise(r=>setTimeout(r));
  assert.deepEqual(p.sent,[['/api/parking/steer-test',{action:'start'}]]);assert.equal(p.nodes.stop.hidden,false);assert.equal(p.nodes.start.hidden,true);
  await p.nodes.stop.onclick();await new Promise(r=>setTimeout(r));assert.equal(p.sent[1][1].action,'stop');
});

test('a refusal is told in words',async()=>{
  const p=page({value:{unavailable:null,last:null}},{error:'no_answer_device'});
  p.view.show(true);await p.view.read();await p.nodes.start.onclick();await new Promise(r=>setTimeout(r));
  assert.equal(p.nodes.note.textContent,WHY.no_answer_device);
});

test('every reason of the device has words, in every language',()=>{
  const source=read('../../car/park_steer.py'),server=read('../server/features/park_steer.py');
  const reasons=new Set([...source.matchAll(/, '([a-z_]+)'\),\n/g),...source.matchAll(/_end\('([a-z_]+)'/g),...source.matchAll(/else '([a-z_]+)', now\)/g),...server.matchAll(/return '([a-z_]+)'/g)].map(m=>m[1]));
  assert.ok(reasons.size>18);assert.deepEqual([...reasons].filter(r=>!(r in WHY)),[]);
  const words=[...read('src/features/cab/park_steer.js').matchAll(/'([^'<>]*[\u4e00-\u9fff][^'<>]*)'/g)].map(m=>m[1]);
  assert.deepEqual(words.filter(w=>!KNOWN.has(w)),[]);
});
